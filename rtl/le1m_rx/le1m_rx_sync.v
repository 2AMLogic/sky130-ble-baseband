// LE 1M RX stage 4: access-address acquisition (model: find_sync) and the
// RSSI window (model: _rssi), plus the sample history the packet engine reads.
//
// The symbol-spaced sums s[n] arrive one per `in_valid`; `n_cnt` counts them.
// Once 313 are held, every new sample evaluates the 40 symbol-spaced taps
// v_j = s[k + 8j], k = n - 312, against the preamble + access-address pattern:
//   D    = (v_0 + ... + v_7) >> 3                   (floor)
//   corr = sum_j p_j (v_j - D),  mag = sum_j |v_j - D|
//   hit  = corr >= 4096*40  &&  8*corr >= 7*mag
// The first hit k0 opens a candidate window of 8 positions (k0 .. k0+7); the
// largest corr wins, the earliest on a tie (numpy argmax). `found` pulses once
// with the winner's sample index and sums. The pipeline is fully strobe driven
// and has no minimum gap between `in_valid` strobes.
//
// `flush` (end of capture, after the pipeline drained) closes a candidate
// window early, the way the model clips it at the end of the stimulus.
module le1m_rx_sync #(
    parameter HIST_W = 44,                     // samples exported to the packet engine
    parameter EXT_HIST = 0,
    localparam SPAN = 8 * 39,
    localparam DEPTH = SPAN + 1
) (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               in_valid,
    input  wire signed [18:0] in_s,
    input  wire [DEPTH*19-1:0] ext_hv,
    input  wire        [8:0]  in_mag,          // filtered |I|,|Q| magnitude of the same sample
    input  wire        [31:0] access_address,
    input  wire               flush,
    input  wire               pkt_done,        // packet engine finished: search again

    output reg         [31:0] n_cnt,           // samples received so far
    output wire [HIST_W*19-1:0] hist,          // hist[j*19 +: 19] = s[n_cnt-1-j]

    output reg                found,           // one-cycle pulse
    output reg                found_flush,     // found was forced by flush (follows `found`)
    output reg         [31:0] found_t,         // sync sample index (last access-address symbol)
    output wire signed [31:0] found_corr,
    output wire signed [31:0] found_sumv,      // sum of the 40 taps at the winner
    output reg         [19:0] found_w          // RSSI window sum ending at found_t
);
    localparam RW    = 320;                    // RSSI window, samples

    localparam S_SEARCH = 2'd0, S_ARG = 2'd1, S_HOLD = 2'd2;

    // --- pattern ----------------------------------------------------------
    wire [39:0] pat = {access_address, access_address[0] ? 8'h55 : 8'hAA};

    // --- history and RSSI window -----------------------------------------
    wire [DEPTH*19-1:0] hv;                    // hv[j*19 +: 19] = s[n_cnt-1-j]
    generate if (EXT_HIST) begin : external_history
        wire _unused_s = &{1'b0, in_s};
        assign hv = ext_hv;
    end else begin : local_history
        wire _unused_ext = &{1'b0, ext_hv};
        rx_sample_hist #(.DEPTH(DEPTH), .W(19)) u_hist (
            .clk(clk), .in_valid(rst_n & in_valid), .in_sample(in_s), .hist(hv));
    end endgenerate
    reg [8:0]  magmem [0:RW-1];
    reg [8:0]  wp;
    reg [19:0] wsum;

    wire [8:0]  mag_old = (n_cnt >= RW) ? magmem[wp] : 9'd0;
    wire [19:0] wsum_next = wsum + {11'd0, in_mag} - {11'd0, mag_old};

    assign hist = hv[HIST_W*19-1:0];

    always @(posedge clk) begin
        if (!rst_n) begin
            n_cnt <= 32'd0;
            wp    <= 9'd0;
            wsum  <= 20'd0;
        end else if (in_valid) begin
            n_cnt <= n_cnt + 32'd1;
            magmem[wp] <= in_mag;
            wp    <= (wp == RW - 1) ? 9'd0 : wp + 9'd1;
            wsum  <= wsum_next;
        end
    end

    // --- metric stage (cycle after the shift) ------------------------------
    // Evaluated from the shifted history one cycle after the strobe, so the
    // result belongs to sample n_cnt-1 even if the next strobe is already due.
    // Exact ranges for arbitrary 19-bit signed in_s in [-2^18, 2^18 - 1]:
    //   sum8_c   in [-2^21, 2^21 - 8]               -> signed [21:0]
    //   d_c      in [-2^18, 2^18 - 1]               -> signed [18:0] (floor div 8)
    //   met_sumv in [-40*2^18, 40*(2^18 - 1)]       -> signed [24:0]
    //   w_c      in [-(2^19 - 1), +(2^19 - 1)]      -> signed [19:0] (-w_c exact)
    //   abs_w_c  in [0, 2^19 - 1]                   -> [18:0]
    //   met_corr in [-40*(2^19 - 1), 40*(2^19 - 1)] -> signed [25:0]
    //   met_mag  in [0, 40*(2^19 - 1)]              -> [24:0]
    reg               strobe_d;
    reg               m_valid;
    reg signed [25:0] m_corr;
    reg signed [24:0] m_sumv;
    reg        [19:0] m_w;
    reg        [31:0] m_t;
    reg               m_ok;

    // Combinational view of the shifted history; only the registered results
    // below are used sequentially, so the clocked block has no blocking writes.
    reg signed [18:0] tap_c;
    reg signed [21:0] sum8_c;
    reg signed [18:0] d_c;
    reg signed [24:0] met_sumv;
    reg signed [19:0] w_c, nw_c, sw_c;
    reg        [18:0] abs_w_c;
    reg signed [25:0] met_corr;
    reg        [24:0] met_mag;
    integer           jj;

    always @* begin
        sum8_c = 22'sd0;
        for (jj = 0; jj < 8; jj = jj + 1) begin
            tap_c  = hv[(SPAN - 8*jj)*19 +: 19];
            sum8_c = sum8_c + $signed({{3{tap_c[18]}}, tap_c});
        end

        d_c = sum8_c[21:3];

        met_sumv = $signed({{3{sum8_c[21]}}, sum8_c});
        for (jj = 8; jj < 40; jj = jj + 1) begin
            tap_c    = hv[(SPAN - 8*jj)*19 +: 19];
            met_sumv = met_sumv + $signed({{6{tap_c[18]}}, tap_c});
        end

        met_corr = 26'sd0;
        met_mag  = 25'd0;
        for (jj = 0; jj < 40; jj = jj + 1) begin
            tap_c    = hv[(SPAN - 8*jj)*19 +: 19];
            w_c      = $signed({tap_c[18], tap_c}) - $signed({d_c[18], d_c});
            nw_c     = -w_c;
            abs_w_c  = w_c[19] ? nw_c[18:0] : w_c[18:0];
            sw_c     = pat[jj] ? w_c : nw_c;
            met_corr = met_corr + $signed({{6{sw_c[19]}}, sw_c});
            met_mag  = met_mag  + {6'd0, abs_w_c};
        end
    end

    // met_corr >= 163840 guarantees met_corr > 0 (sign bit 0), so 8*met_corr
    // and 7*met_mag = 8*met_mag - met_mag are exact in 28-bit unsigned.
    wire [27:0] corr8_u = {met_corr[24:0], 3'b000};
    wire [27:0] mag7_u  = {met_mag, 3'b000} - {3'b000, met_mag};

    always @(posedge clk) begin
        strobe_d <= rst_n & in_valid;
        m_valid  <= 1'b0;
        if (rst_n && strobe_d) begin
            m_valid <= 1'b1;
            m_corr  <= met_corr;
            m_sumv  <= met_sumv;
            m_w     <= wsum;
            m_t     <= n_cnt - 32'd1;
            m_ok    <= (n_cnt >= DEPTH)
                       && (met_corr >= 26'sd163840)
                       && (corr8_u >= mag7_u);
        end
    end

    // --- search / candidate window ----------------------------------------
    reg [1:0]         state;
    reg [2:0]         acnt;                    // candidates seen so far, minus one
    reg signed [25:0] b_corr, found_corr_r;
    reg signed [24:0] b_sumv, found_sumv_r;
    reg        [19:0] b_w;
    reg        [31:0] b_t;

    assign found_corr = $signed({{6{found_corr_r[25]}}, found_corr_r});
    assign found_sumv = $signed({{7{found_sumv_r[24]}}, found_sumv_r});

    wire upd = m_corr > b_corr;

    always @(posedge clk) begin
        found       <= 1'b0;
        found_flush <= 1'b0;
        if (!rst_n) begin
            state <= S_SEARCH;
            acnt  <= 3'd0;
        end else begin
            case (state)
                S_SEARCH: if (m_valid && m_ok) begin
                    b_corr <= m_corr;
                    b_sumv <= m_sumv;
                    b_w    <= m_w;
                    b_t    <= m_t;
                    acnt   <= 3'd0;
                    state  <= S_ARG;
                end
                S_ARG: begin
                    if (m_valid) begin
                        if (upd) begin
                            b_corr <= m_corr;
                            b_sumv <= m_sumv;
                            b_w    <= m_w;
                            b_t    <= m_t;
                        end
                        acnt <= acnt + 3'd1;
                        if (acnt == 3'd6) begin           // eighth candidate
                            found        <= 1'b1;
                            found_t      <= upd ? m_t : b_t;
                            found_corr_r <= upd ? m_corr : b_corr;
                            found_sumv_r <= upd ? m_sumv : b_sumv;
                            found_w      <= upd ? m_w : b_w;
                            state        <= S_HOLD;
                        end
                    end else if (flush) begin
                        found        <= 1'b1;
                        found_flush  <= 1'b1;
                        found_t      <= b_t;
                        found_corr_r <= b_corr;
                        found_sumv_r <= b_sumv;
                        found_w      <= b_w;
                        state        <= S_HOLD;
                    end
                end
                default: if (pkt_done) state <= S_SEARCH;   // S_HOLD
            endcase
        end
    end
endmodule
