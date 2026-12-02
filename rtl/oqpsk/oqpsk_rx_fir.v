// 802.15.4 O-QPSK RX stage 1: channel FIR on I and Q (model:
// oqpsk_rx.channel_filter), plus the alpha-max-beta-min magnitude of the
// filtered pair that the RSSI window sums (model: le1m_rx._rssi). 5-tap
// symmetric FIR 1 4 6 4 1 (sum 16), causal, zero history at reset,
// (acc + 8) >> 4 round half up, saturated to signed 9 bits. Strobe driven: one
// output per in_valid, one clk later. Same ports as le1m_rx_fir.
// The symmetric taps are folded (the pair pre-added) and the weights are
// shift-adds. For signed 8-bit inputs the accumulator lies in [-2040, 2040]
// and the rounded sample in [-128, 127], so the model's 9-bit saturation never
// fires and the magnitude is at most 128 + 64 = 192: the 9-bit ports carry the
// 8-bit results sign / zero extended.
module oqpsk_rx_fir (
    input  wire              clk,
    input  wire              rst_n,   // active-low synchronous reset
    input  wire              in_valid,
    input  wire signed [7:0] in_i,
    input  wire signed [7:0] in_q,
    output reg               out_valid,
    output wire signed [8:0] out_i,
    output wire signed [8:0] out_q,
    output wire        [8:0] out_mag  // max(|i|,|q|) + (min(|i|,|q|) >> 1), <= 192
);
    // hi0 is the previous input sample, hi3 the one four back
    reg signed [7:0] hi0, hi1, hi2, hi3;
    reg signed [7:0] hq0, hq1, hq2, hq3;
    reg signed [7:0] out_i_r, out_q_r;
    reg        [7:0] out_mag_r;

    // Add each symmetric pair in 9 bits (range -256 to 254).
    wire signed [8:0] pi0 = in_i + hi3;
    wire signed [8:0] pi1 = hi0 + hi2;
    wire signed [8:0] pq0 = in_q + hq3;
    wire signed [8:0] pq1 = hq0 + hq2;

    // Sign-extend the pair sums and centre tap before shifting and weighting.
    wire signed [11:0] pi0e = {{3{pi0[8]}}, pi0};
    wire signed [11:0] pi1e = {{3{pi1[8]}}, pi1};
    wire signed [11:0] hi1e = {{4{hi1[7]}}, hi1};
    wire signed [11:0] pq0e = {{3{pq0[8]}}, pq0};
    wire signed [11:0] pq1e = {{3{pq1[8]}}, pq1};
    wire signed [11:0] hq1e = {{4{hq1[7]}}, hq1};

    wire signed [11:0] acc_i = 12'sd8 + pi0e + (pi1e << 2) + ((hi1e << 2) + (hi1e << 1));
    wire signed [11:0] acc_q = 12'sd8 + pq0e + (pq1e << 2) + ((hq1e << 2) + (hq1e << 1));

    // acc >>> 4, in [-128, 127]; the bits below never reach the output
    wire signed [7:0] rnd_i = acc_i[11:4];
    wire signed [7:0] rnd_q = acc_q[11:4];
    wire _unused = &{1'b0, acc_i[3:0], acc_q[3:0]};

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
            {hi0, hi1, hi2, hi3} <= 32'd0;
            {hq0, hq1, hq2, hq3} <= 32'd0;
        end else if (in_valid) begin
            {hi0, hi1, hi2, hi3} <= {in_i, hi0, hi1, hi2};
            {hq0, hq1, hq2, hq3} <= {in_q, hq0, hq1, hq2};
            out_valid <= 1'b1;
            out_i_r   <= rnd_i;
            out_q_r   <= rnd_q;
            out_mag_r <= mx + (mn >> 1);
        end
    end
endmodule
