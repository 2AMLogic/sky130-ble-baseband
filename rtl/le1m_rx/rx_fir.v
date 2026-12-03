// RX stage 1 shared by the LE 1M and 802.15.4 receivers: channel FIR on I and
// Q (model: le1m_rx.channel_filter, oqpsk_rx.channel_filter), plus the
// alpha-max-beta-min magnitude of the filtered pair that the RSSI window sums
// (model: _rssi). Causal, zero history at reset, round half up, saturated to
// signed 9 bits. Strobe driven: one output per in_valid, one clk later.
//
//   MODE 0  LE 1M:    11-tap symmetric FIR 1 4 9 16 22 24 22 16 9 4 1 (sum
//                     128), (acc + 64) >> 7. le1m_rx instantiates this.
//   MODE 1  802.15.4:  5-tap symmetric FIR 1 4 6 4 1 (sum 16), (acc + 8) >> 4.
//                     oqpsk_rx instantiates this.
//   MODE 2  both, `phy` selecting (0 = LE 1M, 1 = 802.15.4) over one history,
//                     one magnitude unit and one set of output registers:
//                     baseband_top instantiates this, where the PHYs never run
//                     together and `phy` changes only under reset.
//
// The symmetric taps are folded (each pair pre-added) and the weights are
// shift-adds. Both tap sets are 1 4 ... 4 1 around a centre tap, so the outer
// pair (x[n] + x[n-H]), the 4x pair (x[n-1] + x[n-H+1]) and 6x the centre are
// common: `base` in [-1280, 1270] and `six` in [-768, 762]. LE 1M adds 9x, 16x
// and 22x pairs and takes the centre at 4x six (24x), 802.15.4 only its
// rounding constant.
// MODE 0 and MODE 1 elaborate to the single-PHY FIR alone: nothing of the
// other PHY's taps or of the selector survives.
// For signed 8-bit inputs the accumulators lie in [-16320, 16320] (LE 1M) and
// [-2040, 2040] (802.15.4) and the rounded sample in [-128, 127], so the
// model's 9-bit saturation never fires and the magnitude is at most
// 128 + 64 = 192: the 9-bit ports carry the 8-bit results sign / zero extended.
module rx_fir #(
    parameter MODE = 0
) (
    input  wire              clk,
    input  wire              rst_n,   // active-low synchronous reset
    input  wire              in_valid,
    input  wire signed [7:0] in_i,
    input  wire signed [7:0] in_q,
    input  wire              phy,     // MODE 2: 0 = LE 1M, 1 = 802.15.4; no effect otherwise
    output reg               out_valid,
    output wire signed [8:0] out_i,
    output wire signed [8:0] out_q,
    output wire        [8:0] out_mag  // max(|i|,|q|) + (min(|i|,|q|) >> 1), <= 192
);
    localparam H = (MODE == 1) ? 4 : 10;   // history depth: taps before the current sample

    // hi[0] is the previous input sample, hi[H-1] the one H back
    reg signed [7:0] hi [0:H-1];
    reg signed [7:0] hq [0:H-1];
    reg signed [7:0] out_i_r, out_q_r;
    reg        [7:0] out_mag_r;
    integer k;

    // The taps both PHYs have, read at the selected PHY's depth on each
    // channel: the outermost tap x[n-H], the partner of h[0] in the 4x pair
    // x[n-H+1] and the centre x[n-H/2] (H is 4 for 802.15.4, 10 for LE 1M).
    // MODE 0 and MODE 1 have one PHY, so `phy` selects nothing there.
    wire sel154 = (MODE == 2) && phy;
    wire signed [7:0] t_out_i = sel154 ? hi[3] : hi[H-1];
    wire signed [7:0] t_p4_i  = sel154 ? hi[2] : hi[H-2];
    wire signed [7:0] t_ctr_i = sel154 ? hi[1] : hi[H/2-1];
    wire signed [7:0] t_out_q = sel154 ? hq[3] : hq[H-1];
    wire signed [7:0] t_p4_q  = sel154 ? hq[2] : hq[H-2];
    wire signed [7:0] t_ctr_q = sel154 ? hq[1] : hq[H/2-1];

    // Add each symmetric pair in 9 bits (range -256 to 254), sign-extend to 12
    // bits and weight by shifts: base = (x[n] + x[n-H]) + 4*(x[n-1] + x[n-H+1])
    // and six = 6 * x[n-H/2].
    wire signed [8:0]  pi0 = in_i + t_out_i;
    wire signed [8:0]  pi1 = hi[0] + t_p4_i;
    wire signed [8:0]  pq0 = in_q + t_out_q;
    wire signed [8:0]  pq1 = hq[0] + t_p4_q;
    wire signed [11:0] pi0e = {{3{pi0[8]}}, pi0};
    wire signed [11:0] pi1e = {{3{pi1[8]}}, pi1};
    wire signed [11:0] pq0e = {{3{pq0[8]}}, pq0};
    wire signed [11:0] pq1e = {{3{pq1[8]}}, pq1};
    wire signed [10:0] hi_ctre = {{3{t_ctr_i[7]}}, t_ctr_i};
    wire signed [10:0] hq_ctre = {{3{t_ctr_q[7]}}, t_ctr_q};
    wire signed [11:0] base_i = pi0e + (pi1e << 2);
    wire signed [11:0] base_q = pq0e + (pq1e << 2);
    wire signed [10:0] six_i  = (hi_ctre << 2) + (hi_ctre << 1);
    wire signed [10:0] six_q  = (hq_ctre << 2) + (hq_ctre << 1);

    // the rounded sample, acc >>> 7 for LE 1M or acc >>> 4 for 802.15.4
    wire signed [7:0] rnd_i, rnd_q;

    generate
        if (MODE != 1) begin : g_le    // the LE 1M taps: MODE 0 and MODE 2
            wire signed [8:0]  pi2 = hi[1] + hi[7];
            wire signed [8:0]  pi3 = hi[2] + hi[6];
            wire signed [8:0]  pi4 = hi[3] + hi[5];
            wire signed [8:0]  pq2 = hq[1] + hq[7];
            wire signed [8:0]  pq3 = hq[2] + hq[6];
            wire signed [8:0]  pq4 = hq[3] + hq[5];
            wire signed [14:0] base_ie = {{3{base_i[11]}}, base_i};
            wire signed [14:0] base_qe = {{3{base_q[11]}}, base_q};
            wire signed [14:0] six_ie  = {{4{six_i[10]}}, six_i};
            wire signed [14:0] six_qe  = {{4{six_q[10]}}, six_q};
            wire signed [14:0] pi2e = {{6{pi2[8]}}, pi2};
            wire signed [14:0] pi3e = {{6{pi3[8]}}, pi3};
            wire signed [14:0] pi4e = {{6{pi4[8]}}, pi4};
            wire signed [14:0] pq2e = {{6{pq2[8]}}, pq2};
            wire signed [14:0] pq3e = {{6{pq3[8]}}, pq3};
            wire signed [14:0] pq4e = {{6{pq4[8]}}, pq4};
            // 64 + base + 24 * centre + 9*(x[n-2] + x[n-8]) + 16*(x[n-3] + x[n-7])
            //      + 22*(x[n-4] + x[n-6]), in [-16320, 16320]
            wire signed [14:0] acc_i = 15'sd64 + base_ie + (six_ie << 2)
                + ((pi2e << 3) + pi2e) + (pi3e << 4) + ((pi4e << 4) + (pi4e << 3) - (pi4e << 1));
            wire signed [14:0] acc_q = 15'sd64 + base_qe + (six_qe << 2)
                + ((pq2e << 3) + pq2e) + (pq3e << 4) + ((pq4e << 4) + (pq4e << 3) - (pq4e << 1));
            wire _unused = &{1'b0, acc_i[6:0], acc_q[6:0]};
        end
        if (MODE != 0) begin : g_oq    // the 802.15.4 accumulator: MODE 1 and MODE 2
            wire signed [11:0] six_ie = {{1{six_i[10]}}, six_i};
            wire signed [11:0] six_qe = {{1{six_q[10]}}, six_q};
            // 8 + base + six, in [-2040, 2040]
            wire signed [11:0] acc_i = 12'sd8 + base_i + six_ie;
            wire signed [11:0] acc_q = 12'sd8 + base_q + six_qe;
            wire _unused = &{1'b0, acc_i[3:0], acc_q[3:0]};
        end
        if (MODE == 0) begin : g_rnd
            assign rnd_i = g_le.acc_i[14:7];
            assign rnd_q = g_le.acc_q[14:7];
        end else if (MODE == 1) begin : g_rnd
            assign rnd_i = g_oq.acc_i[11:4];
            assign rnd_q = g_oq.acc_q[11:4];
        end else begin : g_rnd
            assign rnd_i = phy ? g_oq.acc_i[11:4] : g_le.acc_i[14:7];
            assign rnd_q = phy ? g_oq.acc_q[11:4] : g_le.acc_q[14:7];
        end
    endgenerate

    wire [7:0] abs_i = rnd_i[7] ? -rnd_i : rnd_i;   // |-128| = 128 fits unsigned
    wire [7:0] abs_q = rnd_q[7] ? -rnd_q : rnd_q;
    wire [7:0] mx = (abs_i > abs_q) ? abs_i : abs_q;
    wire [7:0] mn = (abs_i > abs_q) ? abs_q : abs_i;

    assign out_i   = {out_i_r[7], out_i_r};
    assign out_q   = {out_q_r[7], out_q_r};
    assign out_mag = {1'b0, out_mag_r};

    always @(posedge clk) begin
        out_valid <= 1'b0;
        if (!rst_n) begin
            for (k = 0; k < H; k = k + 1) begin
                hi[k] <= 8'sd0;
                hq[k] <= 8'sd0;
            end
        end else if (in_valid) begin
            hi[0] <= in_i;
            hq[0] <= in_q;
            for (k = 1; k < H; k = k + 1) begin
                hi[k] <= hi[k-1];
                hq[k] <= hq[k-1];
            end
            out_valid <= 1'b1;
            out_i_r   <= rnd_i;
            out_q_r   <= rnd_q;
            out_mag_r <= mx + (mn >> 1);
        end
    end
endmodule
