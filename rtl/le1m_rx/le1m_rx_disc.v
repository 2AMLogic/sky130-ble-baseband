// LE 1M RX stage 2a: delay-and-multiply products of the filtered samples
// (model: discriminate, before the angle). re = I*I' + Q*Q', im = Q*I' - I*Q'
// with I', Q' the previous filtered sample (zero before the first), exact in
// signed 19 bits. The first sample sees a zero predecessor, so re = im = 0 and
// the angle is the forced zero the model specifies for sample 0.
// Gauss's three-multiplier complex product: k1 = I*(I' - Q'), k2 = Q'*(I + Q),
// k3 = I'*(Q - I); re = k1 + k2, im = k1 + k3. Every partial product and sum
// stays within signed 19 bits over the whole signed 9-bit port domain.
module le1m_rx_disc (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               in_valid,
    input  wire signed [8:0]  in_i,
    input  wire signed [8:0]  in_q,
    input  wire        [8:0]  in_mag,   // sideband, passed through
    output reg                out_valid,
    output reg  signed [18:0] out_re,
    output reg  signed [18:0] out_im,
    output reg         [8:0]  out_mag
);
    reg signed [8:0] prev_i, prev_q;

    wire signed [9:0]  d_p = $signed({prev_i[8], prev_i}) - $signed({prev_q[8], prev_q});   // I' - Q', [-511, 511]
    wire signed [9:0]  s_i = $signed({in_i[8],   in_i})   + $signed({in_q[8],   in_q});     // I + Q,  [-512, 510]
    wire signed [9:0]  d_i = $signed({in_q[8],   in_q})   - $signed({in_i[8],   in_i});     // Q - I,  [-511, 511]
    wire signed [18:0] m1  = in_i   * d_p;      // I  * (I' - Q'), [-130816, 130816]
    wire signed [18:0] m2  = prev_q * s_i;      // Q' * (I + Q),  [-131072, 131072]
    wire signed [18:0] m3  = prev_i * d_i;      // I' * (Q - I),  [-130816, 130816]

    always @(posedge clk) begin
        out_valid <= 1'b0;
        if (!rst_n) begin
            prev_i <= 9'sd0;
            prev_q <= 9'sd0;
        end else if (in_valid) begin
            prev_i    <= in_i;
            prev_q    <= in_q;
            out_valid <= 1'b1;
            out_re    <= m1 + m2;              // I*I' + Q*Q'
            out_im    <= m1 + m3;              // Q*I' - I*Q'
            out_mag   <= in_mag;
        end
    end
endmodule
