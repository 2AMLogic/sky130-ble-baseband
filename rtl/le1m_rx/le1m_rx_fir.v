// LE 1M RX stage 1: channel FIR on I and Q (model: channel_filter), plus the
// alpha-max-beta-min magnitude of the filtered pair that the RSSI window sums
// (model: _rssi). 11-tap symmetric FIR 1 4 9 16 22 24 22 16 9 4 1 (sum 128),
// causal, zero history at reset, (acc + 64) >> 7 round half up, saturated to
// signed 9 bits. Strobe driven: one output per in_valid, one clk later.
// The symmetric taps are folded (each pair pre-added) and the weights are
// shift-adds. For signed 8-bit inputs the accumulator lies in [-16320, 16320]
// and the rounded sample in [-128, 127], so the model's 9-bit saturation never
// fires and the magnitude is at most 128 + 64 = 192: the 9-bit ports carry the
// 8-bit results sign / zero extended.
module le1m_rx_fir (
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
    // hi0 is the previous input sample, hi9 the one ten back
    reg signed [7:0] hi0, hi1, hi2, hi3, hi4, hi5, hi6, hi7, hi8, hi9;
    reg signed [7:0] hq0, hq1, hq2, hq3, hq4, hq5, hq6, hq7, hq8, hq9;
    reg signed [7:0] out_i_r, out_q_r;
    reg        [7:0] out_mag_r;

    // symmetric pairs x[n-k] + x[n-10+k], each in [-256, 254], and the centre
    // tap x[n-5], all sign-extended to the accumulator width; weights 9 = 8+1,
    // 22 = 16 + 8 - 2, 24 = 16 + 8
    wire signed [14:0] pi0 = {{7{in_i[7]}}, in_i} + {{7{hi9[7]}}, hi9};
    wire signed [14:0] pi1 = {{7{hi0[7]}},  hi0}  + {{7{hi8[7]}},  hi8};
    wire signed [14:0] pi2 = {{7{hi1[7]}},  hi1}  + {{7{hi7[7]}},  hi7};
    wire signed [14:0] pi3 = {{7{hi2[7]}},  hi2}  + {{7{hi6[7]}},  hi6};
    wire signed [14:0] pi4 = {{7{hi3[7]}},  hi3}  + {{7{hi5[7]}},  hi5};
    wire signed [14:0] hi4e = {{7{hi4[7]}}, hi4};
    wire signed [14:0] pq0 = {{7{in_q[7]}}, in_q} + {{7{hq9[7]}}, hq9};
    wire signed [14:0] pq1 = {{7{hq0[7]}},  hq0}  + {{7{hq8[7]}},  hq8};
    wire signed [14:0] pq2 = {{7{hq1[7]}},  hq1}  + {{7{hq7[7]}},  hq7};
    wire signed [14:0] pq3 = {{7{hq2[7]}},  hq2}  + {{7{hq6[7]}},  hq6};
    wire signed [14:0] pq4 = {{7{hq3[7]}},  hq3}  + {{7{hq5[7]}},  hq5};
    wire signed [14:0] hq4e = {{7{hq4[7]}}, hq4};

    wire signed [14:0] acc_i = 15'sd64
        + pi0 + (pi1 << 2) + ((pi2 << 3) + pi2) + (pi3 << 4)
        + ((pi4 << 4) + (pi4 << 3) - (pi4 << 1)) + ((hi4e << 4) + (hi4e << 3));
    wire signed [14:0] acc_q = 15'sd64
        + pq0 + (pq1 << 2) + ((pq2 << 3) + pq2) + (pq3 << 4)
        + ((pq4 << 4) + (pq4 << 3) - (pq4 << 1)) + ((hq4e << 4) + (hq4e << 3));

    // acc >>> 7, in [-128, 127]; the bits below never reach the output
    wire signed [7:0] rnd_i = acc_i[14:7];
    wire signed [7:0] rnd_q = acc_q[14:7];
    wire _unused = &{1'b0, acc_i[6:0], acc_q[6:0]};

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
            {hi0, hi1, hi2, hi3, hi4, hi5, hi6, hi7, hi8, hi9} <= 80'd0;
            {hq0, hq1, hq2, hq3, hq4, hq5, hq6, hq7, hq8, hq9} <= 80'd0;
        end else if (in_valid) begin
            {hi0, hi1, hi2, hi3, hi4, hi5, hi6, hi7, hi8, hi9} <= {in_i, hi0, hi1, hi2, hi3, hi4, hi5, hi6, hi7, hi8};
            {hq0, hq1, hq2, hq3, hq4, hq5, hq6, hq7, hq8, hq9} <= {in_q, hq0, hq1, hq2, hq3, hq4, hq5, hq6, hq7, hq8};
            out_valid <= 1'b1;
            out_i_r   <= rnd_i;
            out_q_r   <= rnd_q;
            out_mag_r <= mx + (mn >> 1);
        end
    end
endmodule
