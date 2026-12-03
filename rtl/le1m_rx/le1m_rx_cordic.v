// LE 1M RX stage 2b: vectoring-mode CORDIC angle (model: cordic_angle).
// 12 iterations, one pipeline register per iteration, full turn = 2^16.
// x < 0 is folded by negating (x, y) and starting at half a turn; arithmetic
// shifts truncate toward minus infinity; the atan table is
// round(atan(2^-i) / 2pi * 2^16); an all-zero input forces the angle to 0; the
// 16-bit accumulator wraps modulo 2^16 as the model's final wrap does.
//
// Every stage register keeps exactly the width of its value range over the
// whole 19-bit input domain (the ranges in the comments are the exact ones,
// from enumerating every reachable (in_x, in_y) pair, 1.4e11 of them), so no
// stage can overflow or drop a bit and the output is bit-identical to the
// unbounded model. Each next y is formed one bit wider than the register it
// lands in and the proven slice of it is taken; the dropped bits are sign
// copies and only feed _unused.
module le1m_rx_cordic #(
    parameter SIDE_W = 9
) (
    input  wire                clk,
    input  wire                rst_n,
    input  wire                in_valid,
    input  wire signed [18:0]  in_x,
    input  wire signed [18:0]  in_y,
    input  wire [SIDE_W-1:0]   in_side,
    output wire                out_valid,
    output wire signed [15:0]  out_angle,
    output wire [SIDE_W-1:0]   out_side
);
    function [15:0] atan_tab(input integer i);
        case (i)
            0:  atan_tab = 16'd8192;
            1:  atan_tab = 16'd4836;
            2:  atan_tab = 16'd2555;
            3:  atan_tab = 16'd1297;
            4:  atan_tab = 16'd651;
            5:  atan_tab = 16'd326;
            6:  atan_tab = 16'd163;
            7:  atan_tab = 16'd81;
            8:  atan_tab = 16'd41;
            9:  atan_tab = 16'd20;
            10: atan_tab = 16'd10;
            default: atan_tab = 16'd5;
        endcase
    endfunction

    // x is never negative after the fold and only grows; y shrinks by about a
    // bit per iteration. Stage 10 reads only x[10] >>> 10, stage 11 only the
    // sign of y[11]; x[11], x[12] and y[12] are never read.
    reg        [18:0] sx0;                       // x[0] = |in_x|,  [0, 262144]
    reg        [19:0] sx1, sx2, sx3, sx4, sx5,   // x[1..9],        [0, 610498]
                       sx6, sx7, sx8, sx9;
    reg        [9:0]  sx10_hi;                   // x[10] >>> 10,   [0, 596]
    reg signed [19:0] sy0;                       // y[0],  [-262144, 262144]
    reg signed [18:0] sy1;                       // y[1],  [-262144, 262143]
    reg signed [18:0] sy2;                       // y[2],  [-262144, 262142]
    reg signed [17:0] sy3;                       // y[3],  [-131072, 131070]
    reg signed [16:0] sy4;                       // y[4],  [-63301, 63300]
    reg signed [16:0] sy5;                       // y[5],  [-34923, 34922]
    reg signed [15:0] sy6;                       // y[6],  [-18485, 18484]
    reg signed [14:0] sy7;                       // y[7],  [-9531, 9530]
    reg signed [13:0] sy8;                       // y[8],  [-4766, 4765]
    reg signed [12:0] sy9;                       // y[9],  [-2383, 2382]
    reg signed [11:0] sy10;                      // y[10], [-1192, 1191]
    reg               up11;                      // y[11] >= 0
    // angle accumulator: a[0] is 0x0000 or 0x8000; a[1] = a[0] +- 8192 is one
    // of 0x2000, 0xe000, 0xa000, 0x6000; a[2] = a[1] +- 4836 (= 1209 * 4) is a
    // multiple of 4. Only the bits that can be non-zero are registered until
    // stage 3 brings the full 16 bits back.
    reg               sa0_b15;
    reg        [2:0]  sa1_hi;                    // a[1] >>> 13
    reg        [13:0] sa2_hi;                    // a[2] >>> 2
    reg        [15:0] sa [3:12];                 // a[3..12]
    reg               sv [0:12];
    reg               sz [0:12];
    reg [SIDE_W-1:0]  ss [0:12];

    wire signed [19:0] fy = {in_y[18], in_y};    // -(-2^18) needs the 20th bit
    wire        [18:0] ax = in_x[18] ? ~in_x + 19'd1 : in_x;   // |in_x|, two's complement

    // stage i reads x[i], y[i]: up[i] = y[i] >= 0, xs = x[i] >> i,
    // ys = y[i] >>> i, then x[i+1] = x[i] + ys (up) or x[i] - ys (down) -- x
    // only ever grows, by |ys|, taken as an unsigned 20-bit magnitude -- and
    // y[i+1] = y[i] - xs (up) or y[i] + xs (down). xs is a part select of x[i],
    // which is the shift. y[i] -+ xs is formed in the width of y[i] (one more
    // where y[i+1] is as wide): in each branch y[i] and xs have opposite signs
    // or y[i] is non-negative, so the sum cannot leave that width.
    wire up [0:11];
    assign up[0]  = ~sy0[19];
    assign up[1]  = ~sy1[18];
    assign up[2]  = ~sy2[18];
    assign up[3]  = ~sy3[17];
    assign up[4]  = ~sy4[16];
    assign up[5]  = ~sy5[16];
    assign up[6]  = ~sy6[15];
    assign up[7]  = ~sy7[14];
    assign up[8]  = ~sy8[13];
    assign up[9]  = ~sy9[12];
    assign up[10] = ~sy10[11];
    assign up[11] = up11;    // the registered sign of y[11], a stage after up[10]

    // stage 0: xs = x[0], ys = y[0]
    wire signed [19:0] xs0 = {1'b0, sx0};
    wire        [19:0] ay0 = up[0] ? sy0 : -sy0;
    wire        [19:0] x1  = {1'b0, sx0} + ay0;
    wire signed [20:0] y1f = up[0] ? {sy0[19], sy0} - xs0 : {sy0[19], sy0} + xs0;

    // a[1] = a[0] +- 8192: with a[0] = 0 -> 0x2000 / 0xe000, with a[0] =
    // 0x8000 -> 0xa000 / 0x6000, so bits 15..13 are enough
    wire        [2:0]  a1 = up[0] ? {sa0_b15, 2'b01} : {~sa0_b15, 2'b11};

    // stage 1: xs = x[1] >>> 1, ys = y[1] >>> 1
    wire signed [18:0] ys1  = sy1 >>> 1;
    wire signed [19:0] ys1e = {ys1[18], ys1};
    wire        [19:0] ay1  = up[1] ? ys1e : -ys1e;
    wire        [19:0] x2   = sx1 + ay1;
    wire signed [19:0] xs1  = {1'b0, sx1[19:1]};
    wire signed [19:0] y2f  = up[1] ? {sy1[18], sy1} - xs1 : {sy1[18], sy1} + xs1;
    // a[2] = a[1] +- 4836 with a[1] a multiple of 0x2000: bits 15..2 only
    wire        [13:0] a2   = up[1] ? {sa1_hi, 11'b0} + 14'd1209
                                    : {sa1_hi, 11'b0} - 14'd1209;

    // stage 2: xs = x[2] >>> 2, ys = y[2] >>> 2
    wire signed [18:0] ys2  = sy2 >>> 2;
    wire signed [19:0] ys2e = {ys2[18], ys2};
    wire        [19:0] ay2  = up[2] ? ys2e : -ys2e;
    wire        [19:0] x3   = sx2 + ay2;
    wire signed [18:0] xs2  = {1'b0, sx2[19:2]};
    wire signed [18:0] y3f  = up[2] ? sy2 - xs2 : sy2 + xs2;
    wire        [15:0] a3   = up[2] ? {sa2_hi, 2'b00} + 16'd2555
                                    : {sa2_hi, 2'b00} - 16'd2555;

    // stage 3: xs = x[3] >>> 3, ys = y[3] >>> 3
    wire signed [17:0] ys3  = sy3 >>> 3;
    wire signed [19:0] ys3e = {{2{ys3[17]}}, ys3};
    wire        [19:0] ay3  = up[3] ? ys3e : -ys3e;
    wire        [19:0] x4   = sx3 + ay3;
    wire signed [17:0] xs3  = {1'b0, sx3[19:3]};
    wire signed [17:0] y4f  = up[3] ? sy3 - xs3 : sy3 + xs3;

    // stage 4: xs = x[4] >>> 4, ys = y[4] >>> 4
    wire signed [16:0] ys4  = sy4 >>> 4;
    wire signed [19:0] ys4e = {{3{ys4[16]}}, ys4};
    wire        [19:0] ay4  = up[4] ? ys4e : -ys4e;
    wire        [19:0] x5   = sx4 + ay4;
    wire signed [17:0] xs4  = {2'b00, sx4[19:4]};
    wire signed [17:0] y5f  = up[4] ? {sy4[16], sy4} - xs4 : {sy4[16], sy4} + xs4;

    // stage 5: xs = x[5] >>> 5, ys = y[5] >>> 5
    wire signed [16:0] ys5  = sy5 >>> 5;
    wire signed [19:0] ys5e = {{3{ys5[16]}}, ys5};
    wire        [19:0] ay5  = up[5] ? ys5e : -ys5e;
    wire        [19:0] x6   = sx5 + ay5;
    wire signed [16:0] xs5  = {2'b00, sx5[19:5]};
    wire signed [16:0] y6f  = up[5] ? sy5 - xs5 : sy5 + xs5;

    // stage 6: xs = x[6] >>> 6, ys = y[6] >>> 6
    wire signed [15:0] ys6  = sy6 >>> 6;
    wire signed [19:0] ys6e = {{4{ys6[15]}}, ys6};
    wire        [19:0] ay6  = up[6] ? ys6e : -ys6e;
    wire        [19:0] x7   = sx6 + ay6;
    wire signed [15:0] xs6  = {2'b00, sx6[19:6]};
    wire signed [15:0] y7f  = up[6] ? sy6 - xs6 : sy6 + xs6;

    // stage 7: xs = x[7] >>> 7, ys = y[7] >>> 7
    wire signed [14:0] ys7  = sy7 >>> 7;
    wire signed [19:0] ys7e = {{5{ys7[14]}}, ys7};
    wire        [19:0] ay7  = up[7] ? ys7e : -ys7e;
    wire        [19:0] x8   = sx7 + ay7;
    wire signed [14:0] xs7  = {2'b00, sx7[19:7]};
    wire signed [14:0] y8f  = up[7] ? sy7 - xs7 : sy7 + xs7;

    // stage 8: xs = x[8] >>> 8, ys = y[8] >>> 8
    wire signed [13:0] ys8  = sy8 >>> 8;
    wire signed [19:0] ys8e = {{6{ys8[13]}}, ys8};
    wire        [19:0] ay8  = up[8] ? ys8e : -ys8e;
    wire        [19:0] x9   = sx8 + ay8;
    wire signed [13:0] xs8  = {2'b00, sx8[19:8]};
    wire signed [13:0] y9f  = up[8] ? sy8 - xs8 : sy8 + xs8;

    // stage 9: xs = x[9] >>> 9, ys = y[9] >>> 9
    wire signed [12:0] ys9  = sy9 >>> 9;
    wire signed [19:0] ys9e = {{7{ys9[12]}}, ys9};
    wire        [19:0] ay9  = up[9] ? ys9e : -ys9e;
    wire        [19:0] x10  = sx9 + ay9;
    wire signed [12:0] xs9  = {2'b00, sx9[19:9]};
    wire signed [12:0] y10f = up[9] ? sy9 - xs9 : sy9 + xs9;

    // stage 10: xs = x[10] >>> 10; only the sign of y[11] = y[10] -+ xs is
    // needed, x[11] is dead
    wire signed [12:0] xs10 = {3'b000, sx10_hi};
    wire signed [12:0] y11f = up[10] ? {sy10[11], sy10} - xs10 : {sy10[11], sy10} + xs10;

    // the sign copies and the bits of x[10] below 10 that the registers drop
    wire _unused = &{1'b0, y1f[20:19], y2f[19], y3f[18], y4f[17], y5f[17], y6f[16],
                     y7f[15], y8f[14], y9f[13], y10f[12], y11f[11:0], x10[9:0]};

    // stage 0: fold
    always @(posedge clk) begin
        sv[0] <= 1'b0;
        if (rst_n && in_valid) begin
            sv[0]   <= 1'b1;
            sx0     <= ax;
            sy0     <= in_x[18] ? -fy : fy;
            sa0_b15 <= in_x[18];
            sz[0]   <= (in_x == 19'sd0) && (in_y == 19'sd0);
            ss[0]   <= in_side;
        end
    end

    // stages 1..11: one register per iteration
    always @(posedge clk) begin
        sx1 <= x1;            sy1 <= y1f[18:0];   sa1_hi <= a1;
        sx2 <= x2;            sy2 <= y2f[18:0];   sa2_hi <= a2;
        sx3 <= x3;            sy3 <= y3f[17:0];   sa[3]  <= a3;
        sx4 <= x4;            sy4 <= y4f[16:0];
        sx5 <= x5;            sy5 <= y5f[16:0];
        sx6 <= x6;            sy6 <= y6f[15:0];
        sx7 <= x7;            sy7 <= y7f[14:0];
        sx8 <= x8;            sy8 <= y8f[13:0];
        sx9 <= x9;            sy9 <= y9f[12:0];
        sx10_hi <= x10[19:10];  sy10 <= y10f[11:0];
        up11 <= ~y11f[12];
    end

    genvar i;
    generate
        for (i = 0; i < 12; i = i + 1) begin : g_pipe
            always @(posedge clk) begin
                sv[i+1] <= rst_n & sv[i];
                sz[i+1] <= sz[i];
                ss[i+1] <= ss[i];
            end
        end
        for (i = 3; i < 12; i = i + 1) begin : g_angle
            always @(posedge clk) begin
                sa[i+1] <= up[i] ? sa[i] + atan_tab(i) : sa[i] - atan_tab(i);
            end
        end
    endgenerate

    assign out_valid = sv[12];
    assign out_angle = sz[12] ? 16'sd0 : $signed(sa[12]);
    assign out_side  = ss[12];
endmodule
