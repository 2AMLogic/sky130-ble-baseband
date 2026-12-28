// 320-sample RSSI window shared by the LE 1M and 802.15.4 receivers (model:
// le1m_rx._rssi, which oqpsk_rx calls directly): the sliding sum of the last WIN
// magnitudes and its scaled value (sum * 205 + 2^15) >> 16 (~ sum / 320, round
// half up). le1m_rx_be instantiates STAGES = 1, oqpsk_rx_be STAGES = 2.
//
// At the edge E that accepts a strobe, stage 1 takes the window sum ending at
// that sample. out_* carry the stage-1 result from E + 1 (STAGES = 1) or the
// stage-2 result from E + 2 (STAGES = 2); stage 2 advances every clk, so out_*
// stays aligned with a consumer's own stage-2 result under back-to-back
// strobes. Zero history at reset: unwritten slots read as zero, and only
// accepted strobes are counted. The sum is exact while WIN magnitudes stay
// below 2^17 / WIN (409 at WIN = 320); the FIR magnitude is at most 192.
module rx_rssi_window #(
    parameter WIN    = 320,
    parameter STAGES = 1
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [8:0]  in_mag,
    output wire        out_valid,
    output wire [16:0] out_sum,         // window sum ending at the sample out_* belong to
    output wire [8:0]  out_rssi
);
    localparam PW = (WIN > 1) ? $clog2(WIN) : 1;

    reg [8:0]    mem [0:WIN-1];
    reg [PW-1:0] wp;
    reg          full;
    reg [16:0]   wsum;

    wire [16:0] mag_old   = full ? {8'd0, mem[wp]} : 17'd0;
    wire [16:0] wsum_next = wsum + {8'd0, in_mag} - mag_old;
    wire [24:0] scaled    = {8'd0, wsum_next} * 25'd205 + 25'd32768;
    wire        _unused_scaled = &{1'b0, scaled[15:0]};

    reg       s1_v;
    reg [8:0] s1_rssi;

    always @(posedge clk) begin
        if (!rst_n) begin
            wp      <= {PW{1'b0}};
            full    <= 1'b0;
            wsum    <= 17'd0;
            s1_v    <= 1'b0;
            s1_rssi <= 9'd0;
        end else begin
            s1_v <= in_valid;
            if (in_valid) begin
                mem[wp] <= in_mag;
                wp   <= (wp == WIN - 1) ? {PW{1'b0}} : wp + {{(PW-1){1'b0}}, 1'b1};
                if (wp == WIN - 1) full <= 1'b1;
                wsum    <= wsum_next;
                s1_rssi <= scaled[24:16];
            end
        end
    end

    generate if (STAGES == 2) begin : g_stage2
        reg        s2_v;
        reg [16:0] s2_sum;
        reg [8:0]  s2_rssi;
        always @(posedge clk) begin
            if (!rst_n) begin
                s2_v    <= 1'b0;
                s2_sum  <= 17'd0;
                s2_rssi <= 9'd0;
            end else begin
                s2_v    <= s1_v;
                s2_sum  <= wsum;
                s2_rssi <= s1_rssi;
            end
        end
        assign out_valid = s2_v;
        assign out_sum   = s2_sum;
        assign out_rssi  = s2_rssi;
    end else begin : g_stage1
        assign out_valid = s1_v;
        assign out_sum   = wsum;
        assign out_rssi  = s1_rssi;
    end endgenerate
endmodule
