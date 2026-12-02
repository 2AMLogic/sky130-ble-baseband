// 802.15.4 O-QPSK RX stage 4: chip-rate differential despreader (model:
// oqpsk_rx.correlate, _accept) and the RSSI window.
//
// For every integrated sample g[n] with n >= 120 this forms the 16 symbol
// correlators over the 31 chip-spaced taps ending at g[n] (tap j is
// g[n - 4*(30 - j)], weight W[m][j] = +/-1 from the chip table, transition
// k = j + 1), and mag = sum |tap|. The model's correlator index is i = n - 120;
// events elsewhere carry the sample index n (= i + WINDOW_END), so this block
// hands n along. One result per input strobe, however closely spaced, in two
// register stages (vector, then argmax/accept):
//
//   o_vec   8 base scores, signed 23          o_best  argmax, lowest index on ties
//   o_ok    corr_best >= 4096*31 and 4*corr_best >= 3*mag
//   o_rsum  sum of the last 320 sideband magnitudes ending at sample n (the
//           model's _rssi window, zero before sample 0), exact in 17 bits
//
// The chip table makes W[m+8] = -W[m]. Only scores 0..7 travel down the
// pipeline; the minimum base score represents the best symbol in 8..15.
module oqpsk_rx_corr #(
    parameter SIDE_W = 9
) (
    input  wire                clk,
    input  wire                rst_n,
    input  wire                in_valid,
    input  wire signed [17:0]  in_g,
    input  wire [SIDE_W-1:0]   in_mag,

    output reg                 o_valid,
    output reg  [31:0]         o_n,
    output reg  [8*23-1:0]    o_vec,
    output reg  [3:0]          o_best,
    output reg                 o_ok,
    output reg  [16:0]         o_rsum
);
    localparam NTAPS    = 31;
    localparam HIST     = 120;            // g[n-1] .. g[n-120]
    localparam RSSI_WIN = 320;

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

    // --- g history and the 31 taps ---------------------------------------------
    reg  [HIST*18-1:0] ghp;                // field d = g[n-1-d]
    reg  [31:0]        nin;                // index of the incoming sample

    wire signed [17:0] tap [0:NTAPS-1];
    wire [17:0]        abs_tap [0:NTAPS-1];
    reg  [21:0]        msum;             // <= 31 * 2^17
    wire [8*23-1:0]    vec_c;
    genvar j, g, b;
    generate for (j = 0; j < NTAPS; j = j + 1) begin : taps
        if (j == NTAPS - 1) begin : newest
            assign tap[j] = in_g;
        end else begin : delayed
            assign tap[j] = ghp[(4*(NTAPS - 1 - j) - 1)*18 +: 18];
        end
        // Unsigned magnitude also represents abs(-131072).
        assign abs_tap[j] = tap[j][17] ? (18'd0 - tap[j]) : tap[j];
    end endgenerate

    integer a;
    always @* begin
        msum = 22'd0;
        for (a = 0; a < NTAPS; a = a + 1)
            msum = msum + {4'd0, abs_tap[a]};
    end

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

    function signed [22:0] sext23(input signed [19:0] v);
        begin
            sext23 = {{3{v[19]}}, v};
        end
    endfunction

    generate for (b = 0; b < 8; b = b + 1) begin : correlators
        // The four-chip rotation makes group b start positive for symbol b.
        // Accumulating from there in distinct stage wires leaves seven
        // additions/subtractions and keeps the forward order explicit.
        localparam G0 = (b + 0) % 8, G1 = (b + 1) % 8, G2 = (b + 2) % 8, G3 = (b + 3) % 8;
        localparam G4 = (b + 4) % 8, G5 = (b + 5) % 8, G6 = (b + 6) % 8, G7 = (b + 7) % 8;
        wire signed [22:0] t0 = sext23(term[b][G0]), t1 = sext23(term[b][G1]);
        wire signed [22:0] t2 = sext23(term[b][G2]), t3 = sext23(term[b][G3]);
        wire signed [22:0] t4 = sext23(term[b][G4]), t5 = sext23(term[b][G5]);
        wire signed [22:0] t6 = sext23(term[b][G6]), t7 = sext23(term[b][G7]);
        wire signed [22:0] acc0 = WNEG[b*NTAPS + 4*G0] ? 23'sd0 - t0 : 23'sd0 + t0;
        wire signed [22:0] acc1 = WNEG[b*NTAPS + 4*G1] ? acc0   - t1 : acc0   + t1;
        wire signed [22:0] acc2 = WNEG[b*NTAPS + 4*G2] ? acc1   - t2 : acc1   + t2;
        wire signed [22:0] acc3 = WNEG[b*NTAPS + 4*G3] ? acc2   - t3 : acc2   + t3;
        wire signed [22:0] acc4 = WNEG[b*NTAPS + 4*G4] ? acc3   - t4 : acc3   + t4;
        wire signed [22:0] acc5 = WNEG[b*NTAPS + 4*G5] ? acc4   - t5 : acc4   + t5;
        wire signed [22:0] acc6 = WNEG[b*NTAPS + 4*G6] ? acc5   - t6 : acc5   + t6;
        wire signed [22:0] acc7 = WNEG[b*NTAPS + 4*G7] ? acc6   - t7 : acc6   + t7;
        assign vec_c[b*23 +: 23] = acc7;
    end endgenerate

    // --- RSSI window ------------------------------------------------------------
    reg [SIDE_W-1:0] mbuf [0:RSSI_WIN-1];
    reg [8:0]        mpos;
    reg              mfull;      // every window slot written since reset (slots read as zero until then)
    reg [16:0]       wsum;
    wire [16:0]      wsum_next = wsum + {{(17-SIDE_W){1'b0}}, in_mag} - (mfull ? {{(17-SIDE_W){1'b0}}, mbuf[mpos]} : 17'd0);

    // --- stage 1: vector --------------------------------------------------------
    reg                s1_valid;
    reg  [31:0]        s1_n;
    reg  [8*23-1:0]   s1_vec;
    reg  [21:0]        s1_mag;
    reg  [16:0]        s1_rsum;

    always @(posedge clk) begin
        s1_valid <= 1'b0;
        if (!rst_n) begin
            ghp  <= {HIST*18{1'b0}};
            nin  <= 32'd0;
            mpos <= 9'd0;
            wsum <= 17'd0;
            mfull <= 1'b0;
        end else if (in_valid) begin
            ghp  <= {ghp[(HIST-1)*18-1:0], in_g};
            nin  <= nin + 32'd1;
            mbuf[mpos] <= in_mag;
            mpos <= (mpos == RSSI_WIN - 1) ? 9'd0 : mpos + 9'd1;
            if (mpos == RSSI_WIN - 1) mfull <= 1'b1;
            wsum <= wsum_next;
            if (nin >= HIST) begin
                s1_valid <= 1'b1;
                s1_n     <= nin;
                s1_vec   <= vec_c;
                s1_mag   <= msum;
                s1_rsum  <= wsum_next;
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

    always @(posedge clk) begin
        o_valid <= 1'b0;
        if (rst_n && s1_valid) begin
            o_valid <= 1'b1;
            o_n     <= s1_n;
            o_vec   <= s1_vec;
            o_best  <= best_c;
            o_ok    <= ok_c;
            o_rsum  <= s1_rsum;
        end
    end

endmodule
