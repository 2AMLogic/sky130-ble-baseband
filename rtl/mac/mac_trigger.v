// Timestamp counter and compare trigger (decision 0006 row 10,
// spec/host-interface.md section 4).
//
// Counter: `ts_tick` counts microseconds (CLK_PER_US core cycles per tick,
// 32 at 32 MHz, 16 at 16 MHz), `ts_sub` counts core cycles inside the tick.
// Both are zero in the first cycle after reset release. With EXT_TS = 0 the
// block counts for itself; with EXT_TS = 1 it has no counter and `ts_tick` /
// `ts_sub` are `ext_tick` / `ext_sub`, the timebase another block owns
// (baseband_top gives it host_timestamp's counter, the one the host reads, so
// the compare cannot skew against TS_TICK / TS_SUB).
//
// Trigger: `trig_arm` (one-cycle strobe) latches `trig_cmp` and the TX/RX
// selection. The trigger fires when the counter equals the compare value at
// sub-tick 0, so its resolution is 1 us, and the fire time is a fixed number
// of cycles after that instant (jitter 0 cycles in this block; spec allows 1).
// Arm at least one tick ahead: a compare value already in the past does not
// fire until the 32-bit tick wraps (about 71.6 minutes). A fire disarms.
// `trig_cancel` disarms and wins over `trig_arm` on the same edge.
module mac_trigger #(
    parameter integer CLK_PER_US = 32,   // 2..32 (sub-tick field is 5 bits); EXT_TS = 0 only
    parameter integer EXT_TS     = 0     // 0: own counter, 1: ext_tick / ext_sub
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        trig_arm,
    input  wire        trig_cancel,
    input  wire [31:0] trig_cmp,
    input  wire        trig_mode_tx,      // sampled at arm: 1 = start TX, 0 = start RX
    input  wire [31:0] ext_tick,          // EXT_TS = 1: the shared counter, 1 us ticks
    input  wire [4:0]  ext_sub,           //            ... and its core cycles inside the tick
    output wire [31:0] ts_tick,
    output wire [4:0]  ts_sub,
    output reg         trig_armed,
    output reg         trig_fire,         // strobe, any mode (event TRIGGER)
    output wire        trig_start_tx,     // strobe
    output wire        trig_start_rx      // strobe
);
    reg [31:0] cmp_q;
    reg        mode_tx_q;
    reg        fire_tx, fire_rx;

    assign trig_start_tx = fire_tx;
    assign trig_start_rx = fire_rx;

    generate if (EXT_TS == 0) begin : g_own_counter
        reg [31:0] tick;
        reg [4:0]  sub;
        always @(posedge clk) begin
            if (!rst_n) begin
                tick <= 32'd0;
                sub  <= 5'd0;
            end else if (sub == 5'(CLK_PER_US - 1)) begin
                sub  <= 5'd0;
                tick <= tick + 32'd1;
            end else begin
                sub <= sub + 5'd1;
            end
        end
        assign ts_tick = tick;
        assign ts_sub  = sub;
        wire _unused_ext = &{1'b0, ext_tick, ext_sub};
    end else begin : g_shared_counter
        assign ts_tick = ext_tick;
        assign ts_sub  = ext_sub;
    end endgenerate

    always @(posedge clk) begin
        trig_fire <= 1'b0;
        fire_tx   <= 1'b0;
        fire_rx   <= 1'b0;
        if (!rst_n) begin
            trig_armed <= 1'b0;
            cmp_q      <= 32'd0;
            mode_tx_q  <= 1'b0;
        end else begin
            if (trig_armed && ts_tick == cmp_q && ts_sub == 5'd0) begin
                trig_armed <= 1'b0;
                trig_fire  <= 1'b1;
                fire_tx    <= mode_tx_q;
                fire_rx    <= ~mode_tx_q;
            end
            if (trig_arm) begin
                trig_armed <= 1'b1;
                cmp_q      <= trig_cmp;
                mode_tx_q  <= trig_mode_tx;
            end
            if (trig_cancel)
                trig_armed <= 1'b0;
        end
    end
endmodule
