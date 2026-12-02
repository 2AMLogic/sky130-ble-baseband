// LE 1M Gaussian pulse shaper: 33-tap FIR at 8 Msps over an NRZ (+1/-1)
// sequence, integer arithmetic only. Bit-exact with gaussian_shape() in
// sim/model/le1m_tx.py: taps are GAUSS_TAPS (copied, not re-derived),
// round half up at TAP_SHIFT = 10, saturate to int8. A position that is
// before the start or past the end of the input counts as 0 (`shv` clear),
// so the filter starts from a zero state and drains back to zero.
//
// Taps 0..6 and 26..32 are zero, so only slots 7..25 are read, and the taps
// are symmetric about slot 16 (GAUSS_TAPS[k] = GAUSS_TAPS[32-k]):
//   k = 7    8    9    10    11    12    13    14    15    16
//   T = 1    5   26   112   382  1040  2266  3952  5517  6166
// Each pair (k, 32-k) contributes T(k) * (sv(k) + sv(32-k)), one of
// 0, +-T, +-2T. Every running sum below is exact in its width (the bound is
// 2 * (T(7) + ... + T(k))): with the centre tap and the +512 rounding
// constant the total is in [-32256, 33280], so the shifted result is in
// [-32, +32] and the int8 saturation never engages.
module le1m_gauss (
    input  wire             clk,
    input  wire             rst_n,   // active-low synchronous reset
    input  wire             clr,     // forget all history (new packet)
    input  wire             shift,   // take one input sample
    input  wire             din,     // NRZ sample: 1 = +1, 0 = -1
    input  wire             dvalid,  // 0 = the sample is zero (outside the packet)
    output wire signed [7:0] dev     // FIR output for the history as of the last `shift`
);
    localparam integer LAST = 25;    // highest non-zero tap

    reg [LAST:0] sh;    // sh[k]  = sign of the sample k slots ago
    reg [LAST:0] shv;   // shv[k] = that sample is inside the packet

    // one slot as a signed unit, 0 outside the packet
    function signed [2:0] sv(input v, input s);
        sv = v ? (s ? 3'sd1 : -3'sd1) : 3'sd0;
    endfunction

    // pair multipliers, each in -2 .. 2
    wire signed [2:0]  m7  = sv(shv[7],  sh[7])  + sv(shv[25], sh[25]);
    wire signed [2:0]  m8  = sv(shv[8],  sh[8])  + sv(shv[24], sh[24]);
    wire signed [2:0]  m9  = sv(shv[9],  sh[9])  + sv(shv[23], sh[23]);
    wire signed [2:0]  m10 = sv(shv[10], sh[10]) + sv(shv[22], sh[22]);
    wire signed [2:0]  m11 = sv(shv[11], sh[11]) + sv(shv[21], sh[21]);
    wire signed [2:0]  m12 = sv(shv[12], sh[12]) + sv(shv[20], sh[20]);
    wire signed [2:0]  m13 = sv(shv[13], sh[13]) + sv(shv[19], sh[19]);
    wire signed [2:0]  m14 = sv(shv[14], sh[14]) + sv(shv[18], sh[18]);
    wire signed [2:0]  m15 = sv(shv[15], sh[15]) + sv(shv[17], sh[17]);

    // running sums, each sign-extended into the exact width of the next step
    wire signed [4:0]  p8  = m7 * 5'sd1   + m8  * 5'sd5;                          // |p8|  <= 12
    wire signed [7:0]  p9  = $signed({{3{p8[4]}},  p8})  + m9  * 8'sd26;         // |p9|  <= 64
    wire signed [9:0]  p10 = $signed({{2{p9[7]}},  p9})  + m10 * 10'sd112;       // |p10| <= 288
    wire signed [11:0] p11 = $signed({{2{p10[9]}}, p10}) + m11 * 12'sd382;       // |p11| <= 1052
    wire signed [12:0] p12 = $signed({{1{p11[11]}}, p11}) + m12 * 13'sd1040;     // |p12| <= 3132
    wire signed [13:0] p13 = $signed({{1{p12[12]}}, p12}) + m13 * 14'sd2266;     // |p13| <= 7664
    wire signed [14:0] p14 = $signed({{1{p13[13]}}, p13}) + m14 * 15'sd3952;     // |p14| <= 15568
    wire signed [15:0] p15 = $signed({{1{p14[14]}}, p14}) + m15 * 16'sd5517;     // |p15| <= 26602
    // centre tap 16 with the +512 rounding constant folded in
    wire signed [16:0] sum_rnd = $signed({p15[15], p15})
                               + (shv[16] ? (sh[16] ? 17'sd6678 : -17'sd5654) : 17'sd512);

    assign dev = {sum_rnd[16], sum_rnd[16:10]};    // sum_rnd >>> 10
    wire _unused = &{1'b0, sum_rnd[9:0]};          // the bits the shift drops

    always @(posedge clk) begin
        if (!rst_n || clr) begin
            sh  <= {(LAST+1){1'b0}};
            shv <= {(LAST+1){1'b0}};
        end else if (shift) begin
            sh  <= {sh[LAST-1:0], din};
            shv <= {shv[LAST-1:0], dvalid};
        end
    end
endmodule
