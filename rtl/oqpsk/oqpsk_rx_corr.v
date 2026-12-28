// 802.15.4 O-QPSK RX stage 4: chip-rate differential despreader (model:
// oqpsk_rx.correlate, _accept), and the RSSI window when it stands alone.
//
// For every integrated sample g[n] with n >= 120 this forms the 16 symbol
// correlators over the 31 chip-spaced taps ending at g[n] (tap j is
// g[n - 4*(30 - j)], weight W[m][j] = +/-1 from the chip table, transition
// k = j + 1), and mag = sum |tap|. The taps advance four samples at a time,
// so mag is a stride-4 sliding sum over four phases, msum(n-1) .. msum(n-4):
// msum(n) = msum(n-4) - |g[n-124]| + |g[n]|, with nothing leaving before
// n = 124. The model's correlator index is i = n - 120; events elsewhere
// carry the sample index n (= i + WINDOW_END), so this block hands n along.
// One result per input strobe, however closely spaced, in two register
// stages (vector, then argmax/accept):
//
//   o_corr0      symbol-0 score, signed 23
//   o_best       argmax, lowest index on ties
//   o_ok         corr_best >= 4096*31 and 4*corr_best >= 3*mag
//   o_rsum       EXT_RSSI = 0: sum of the last 320 sideband magnitudes ending
//                at sample n, from the shared rx_rssi_window (the model's
//                _rssi window, zero before sample 0), exact in 17 bits and in
//                stage 2 with the rest of the result. EXT_RSSI = 1
//                (oqpsk_rx_be): 0 -- the backend owns the window and feeds its
//                scaled value to the packet engine, so this module carries no
//                RSSI state.
//   o_prev_step  the model's timing step (-1 / +1 / 0, two's complement) of
//                the previous result's winner, from its scores one index
//                before that result, at it, and at the index now reporting
//
// The chip table makes W[m+8] = -W[m]. Only scores 0..7 travel down the
// pipeline; the minimum base score represents the best symbol in 8..15.
module oqpsk_rx_corr #(
    parameter EXT_HIST = 0,
    parameter EXT_RSSI = 0,               // 1: the RSSI window is outside this module
    localparam HIST = 120,               // correlator window: g[n-120] .. g[n]
    localparam HIST_G = HIST + 4         // departing sample of the stride-4 sum
) (
    input  wire                clk,
    input  wire                rst_n,
    input  wire                in_valid,
    input  wire signed [17:0]  in_g,
    input  wire [HIST_G*18-1:0] ext_ghp,
    input  wire [8:0]          in_mag,          // EXT_RSSI = 0: magnitude of the incoming sample

    output reg                 o_valid,
    output reg  [31:0]         o_n,
    output wire [22:0]         o_corr0,
    output reg  [1:0]          o_prev_step,
    output reg  [3:0]          o_best,
    output reg                 o_ok,
    output wire [16:0]         o_rsum
);
    localparam NTAPS    = 31;

    // --- chip table (same as oqpsk_tx.v) and the weight matrix -----------------
    localparam [31:0] BASE = 32'b11011001110000110101001000101110;

    function chip_of(input [3:0] s, input [4:0] ci);
        reg [4:0] idx;
        begin
            idx     = ci - {s[2:0], 2'b00};
            chip_of = BASE[31 - idx] ^ (s[3] & ci[0]);
        end
    endfunction

    // bit m*31+j set: W[m][j] = -1. Transition k = j+1 turns the phase by
    // -c_k c_{k-1} (k even) or +c_k c_{k-1} (k odd).
    function [8*NTAPS-1:0] build_wneg(input dummy);
        integer m, j;
        reg [4:0] k;
        reg same;
        begin
            build_wneg = {8*NTAPS{dummy & 1'b0}};
            for (m = 0; m < 8; m = m + 1)
                for (j = 0; j < NTAPS; j = j + 1) begin
                    k    = j[4:0] + 5'd1;
                    same = (chip_of(m[3:0], k) == chip_of(m[3:0], k - 5'd1));
                    build_wneg[m*NTAPS + j] = k[0] ? ~same : same;
                end
        end
    endfunction
    localparam [8*NTAPS-1:0] WNEG = build_wneg(1'b0);

    // --- g history and the stride-4 sliding sum --------------------------------
    // ghp has no reset: each field is written before it is read (the taps
    // from n = 120 on, the leaving sample from n = 124 on). The phase sums
    // and gfull do reset, so nothing of a capture outlives rst_n.
    wire [HIST_G*18-1:0] ghp;             // field d = g[n-1-d]
    // The correlator reads every fourth word of the sample-rate history.
    wire _unused_between_taps = &{1'b0, ghp};
    generate if (EXT_HIST) begin : external_history
        assign ghp = ext_ghp;
    end else begin : local_history
        wire _unused_ext = &{1'b0, ext_ghp};
        rx_sample_hist #(.DEPTH(HIST_G), .W(18)) u_hist (
            .clk(clk), .in_valid(rst_n & in_valid), .in_sample(in_g), .hist(ghp));
    end endgenerate
    reg  [31:0]          nin;             // index of the incoming sample
    reg  [21:0]          msum_pipe [0:3]; // msum(n-1) .. msum(n-4)
    reg                  gfull;           // sample n-124 has been accepted

    wire signed [17:0] tap [0:NTAPS-1];
    wire [8*23-1:0]    vec_c;
    genvar j, g, b;
    generate for (j = 0; j < NTAPS; j = j + 1) begin : taps
        if (j == NTAPS - 1) begin : newest
            assign tap[j] = in_g;
        end else begin : delayed
            assign tap[j] = ghp[(4*(NTAPS - 1 - j) - 1)*18 +: 18];
        end
    end endgenerate

    // Unsigned magnitude also represents abs(-131072).
    wire signed [17:0] old_g   = ghp[(HIST_G-1)*18 +: 18];
    wire [17:0]        in_abs  = in_g[17] ? (18'd0 - in_g) : in_g;
    wire [17:0]        old_abs = gfull ? (old_g[17] ? (18'd0 - old_g) : old_g) : 18'd0;
    // <= 31 * 2^17, in 22 bits; old_abs is one of msum_pipe[3]'s 31 terms.
    wire [21:0]        msum_next = msum_pipe[3] - {4'd0, old_abs} + {4'd0, in_abs};

    // Normalize each group to a positive first tap. Bit k in a pattern
    // reverses tap k+1. The chip table uses six quad patterns and four tail
    // patterns; WNEG selects them at elaboration, so symbols share the sums.
    wire signed [19:0] term [0:7][0:7];   // [symbol][group], before the group's sign
    generate for (g = 0; g < 8; g = g + 1) begin : groups
        localparam J = 4*g;
        wire signed [18:0] sum01  = tap[J] + tap[J+1];
        wire signed [18:0] diff01 = tap[J] - tap[J+1];
        if (g < 7) begin : quad
            wire signed [18:0] sum23  = tap[J+2] + tap[J+3];
            wire signed [18:0] diff23 = tap[J+2] - tap[J+3];
            wire signed [19:0] partial [0:7];
            assign partial[3'b000] = sum01  + sum23;
            assign partial[3'b100] = sum01  + diff23;
            assign partial[3'b010] = sum01  - diff23;
            assign partial[3'b110] = sum01  - sum23;
            assign partial[3'b101] = diff01 + diff23;
            assign partial[3'b011] = diff01 - diff23;
            for (b = 0; b < 8; b = b + 1) begin : symbol
                localparam W = b*NTAPS + J;
                localparam [2:0] PATTERN = WNEG[W+1 +: 3] ^ {3{WNEG[W]}};
                assign term[b][g] = partial[PATTERN];
            end
        end else begin : tail
            wire signed [18:0] last = {tap[J+2][17], tap[J+2]};
            wire signed [19:0] partial [0:3];
            assign partial[2'b00] = sum01  + last;
            assign partial[2'b10] = sum01  - last;
            assign partial[2'b01] = diff01 + last;
            assign partial[2'b11] = diff01 - last;
            for (b = 0; b < 8; b = b + 1) begin : symbol
                localparam W = b*NTAPS + J;
                localparam [1:0] PATTERN = WNEG[W+1 +: 2] ^ {2{WNEG[W]}};
                assign term[b][g] = partial[PATTERN];
            end
        end
    end endgenerate

    generate for (b = 0; b < 8; b = b + 1) begin : correlators
        // The four-chip rotation makes group b start positive for symbol b.
        // A three-level tree of exact widths (21, 22, 23 bits; a score is
        // below 31 * 2^17 in magnitude) takes every node's left operand as
        // positive and carries its sign to the node above, so the WNEG bits
        // only choose add or subtract. The root's sign is
        // WNEG[b*NTAPS + 4*G0] = 0 for every b: no negator is left.
        localparam G0 = (b + 0) % 8, G1 = (b + 1) % 8, G2 = (b + 2) % 8, G3 = (b + 3) % 8;
        localparam G4 = (b + 4) % 8, G5 = (b + 5) % 8, G6 = (b + 6) % 8, G7 = (b + 7) % 8;
        localparam S0 = WNEG[b*NTAPS + 4*G0], S1 = WNEG[b*NTAPS + 4*G1];
        localparam S2 = WNEG[b*NTAPS + 4*G2], S3 = WNEG[b*NTAPS + 4*G3];
        localparam S4 = WNEG[b*NTAPS + 4*G4], S5 = WNEG[b*NTAPS + 4*G5];
        localparam S6 = WNEG[b*NTAPS + 4*G6], S7 = WNEG[b*NTAPS + 4*G7];
        wire signed [20:0] l1_0 = (S0 ^ S1) ? term[b][G0] - term[b][G1] : term[b][G0] + term[b][G1];
        wire signed [20:0] l1_1 = (S2 ^ S3) ? term[b][G2] - term[b][G3] : term[b][G2] + term[b][G3];
        wire signed [20:0] l1_2 = (S4 ^ S5) ? term[b][G4] - term[b][G5] : term[b][G4] + term[b][G5];
        wire signed [20:0] l1_3 = (S6 ^ S7) ? term[b][G6] - term[b][G7] : term[b][G6] + term[b][G7];
        wire signed [21:0] l2_0 = (S0 ^ S2) ? l1_0 - l1_1 : l1_0 + l1_1;
        wire signed [21:0] l2_1 = (S4 ^ S6) ? l1_2 - l1_3 : l1_2 + l1_3;
        wire signed [22:0] l3   = (S0 ^ S4) ? l2_0 - l2_1 : l2_0 + l2_1;
        assign vec_c[b*23 +: 23] = S0 ? -l3 : l3;
    end endgenerate

    // --- RSSI window ------------------------------------------------------------
    generate if (EXT_RSSI) begin : g_rssi_external
        wire _unused_mag = &{1'b0, in_mag};
        assign o_rsum = 17'd0;
    end else begin : g_rssi_local
        wire        rssi_v;
        wire [8:0]  rssi_scaled;
        wire _unused_rssi = &{1'b0, rssi_v, rssi_scaled};
        rx_rssi_window #(.STAGES(2)) u_rssi (
            .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_mag(in_mag),
            .out_valid(rssi_v), .out_sum(o_rsum), .out_rssi(rssi_scaled));
    end endgenerate

    // --- stage 1: vector --------------------------------------------------------
    reg                s1_valid;
    reg  [31:0]        s1_n;
    reg  [8*23-1:0]   s1_vec;
    reg  [21:0]        s1_mag;

    always @(posedge clk) begin
        s1_valid <= 1'b0;
        if (!rst_n) begin
            nin  <= 32'd0;
            msum_pipe[0] <= 22'd0;
            msum_pipe[1] <= 22'd0;
            msum_pipe[2] <= 22'd0;
            msum_pipe[3] <= 22'd0;
            gfull <= 1'b0;
        end else if (in_valid) begin
            nin  <= nin + 32'd1;
            msum_pipe[0] <= msum_next;
            msum_pipe[1] <= msum_pipe[0];
            msum_pipe[2] <= msum_pipe[1];
            msum_pipe[3] <= msum_pipe[2];
            if (nin >= HIST_G - 1) gfull <= 1'b1;
            if (nin >= HIST) begin
                s1_valid <= 1'b1;
                s1_n     <= nin;
                s1_vec   <= vec_c;
                s1_mag   <= msum_next;
            end
        end
    end

    // --- stage 2: argmax and accept --------------------------------------------
    reg signed [22:0] max_v, min_v;
    reg [2:0] max_i, min_i;
    integer m;
    always @* begin
        max_v = s1_vec[22:0];
        min_v = s1_vec[22:0];
        max_i = 3'd0;
        min_i = 3'd0;
        for (m = 1; m < 8; m = m + 1) begin
            if ($signed(s1_vec[m*23 +: 23]) > max_v) begin
                max_v = s1_vec[m*23 +: 23];
                max_i = m[2:0];
            end
            if ($signed(s1_vec[m*23 +: 23]) < min_v) begin
                min_v = s1_vec[m*23 +: 23];
                min_i = m[2:0];
            end
        end
    end

    // All scores have magnitude < 2^22. A tie across halves goes to max_i.
    wire signed [22:0] neg_min = -min_v;
    wire               neg_wins = neg_min > max_v;
    wire [3:0]         best_c = neg_wins ? {1'b1, min_i} : {1'b0, max_i};
    wire [21:0]        cb_u = neg_wins ? neg_min[21:0] : max_v[21:0];
    wire [23:0]        cb4 = {cb_u, 2'b00};
    wire [23:0]        mag3 = {2'b00, s1_mag} + {1'b0, s1_mag, 1'b0};
    wire               ok_c = (cb_u >= 22'd126976) && (cb4 >= mag3);  // 4096 * 31

    // s2_vec is the previous result, vec(k-1); the registers below are the
    // previous winner and its base scores at k-2 and k-1.
    reg  [8*23-1:0]   s2_vec;
    reg signed [22:0] o_va, o_vb;
    // The previous winner's score at the index now reporting. Symbols 8..15
    // negate all three scores. Reverse their comparisons, retaining the
    // early neighbour's priority if both neighbours tie.
    wire signed [22:0] vc_c = s1_vec[o_best[2:0]*23 +: 23];
    wire step_dn = o_best[3] ? (o_va < o_vb && o_va <= vc_c) : (o_va > o_vb && o_va >= vc_c);
    wire step_up = !step_dn && (o_best[3] ? vc_c < o_vb : vc_c > o_vb);
    wire [1:0] step_c = step_dn ? 2'b11 : step_up ? 2'b01 : 2'b00;     // two's complement -1, +1, 0

    assign o_corr0 = s2_vec[22:0];

    always @(posedge clk) begin
        o_valid <= 1'b0;
        if (rst_n && s1_valid) begin
            o_valid    <= 1'b1;
            o_n        <= s1_n;
            s2_vec     <= s1_vec;
            o_best     <= best_c;
            o_va       <= s2_vec[best_c[2:0]*23 +: 23];
            o_vb       <= best_c[3] ? min_v : max_v;
            o_prev_step <= step_c;
            o_ok       <= ok_c;
        end
    end

endmodule
