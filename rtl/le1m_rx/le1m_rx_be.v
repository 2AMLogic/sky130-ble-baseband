// LE 1M receive backend. The RSSI window, the synchronizer and the packet
// engine consume the 8-sample integrator output and its history.
//
// The window is the shared rx_rssi_window (model: _rssi) at STAGES = 1, on the
// backend's own in_valid and in_mag: the scaled RSSI of a sample stands one clk
// after its strobe, when the synchronizer's metric stage takes it, and travels
// with that sample's metric to the acquisition result the packet engine
// captures on `found`.
//
// Trace taps (`ev_*`) and `rssi_lin` carry the 0007 records the model emits
// (bit, sync, tbound, cfo, crc, rssi) with the model's sample index, as in
// le1m_rx. `agc_hold` follows sync to the end of the packet; the AGC policy
// itself is not in this block.
module le1m_rx_be #(
    parameter HIST_W = 44
) (
    input  wire              clk,
    input  wire              rst_n,           // active-low synchronous reset

    input  wire              in_valid,
    input  wire [313*19-1:0] hv,
    input  wire        [8:0] in_mag,          // RSSI magnitude for this integrated sample

    // configuration (static while a packet is in flight)
    input  wire [31:0]       access_address,
    input  wire [23:0]       crc_init,
    input  wire              dewhiten_en,     // 0 = none, as in the model; 1 = LE whitening
    input  wire [5:0]        chan,            // channel index for the whitening preset

    // end of capture: pulse at least 16 clk after the last rx_valid
    input  wire              rx_flush,

    // front-end hooks
    output wire              agc_hold,
    output wire              rssi_valid,
    output wire [8:0]        rssi_lin,        // the model's linear RSSI, valid with rssi_valid

    // packet status
    output wire              pkt_done,        // one-cycle pulse when the packet (or its truncated remainder) ended
    output wire              pkt_crc_ok,      // valid after pkt_done, CRC-24 check passed
    output wire              lag_overrun,     // sticky: the packet engine fell behind the history window

    // trace taps
    output wire              ev_valid,
    output wire [3:0]        ev_kind,         // 1 bit, 2 sync, 3 tbound, 4 cfo, 5 crc, 6 rssi
    output wire [31:0]       ev_index,
    output wire [23:0]       ev_value
);
    wire [31:0]              n_cnt;
    wire [HIST_W*19-1:0]     hist;
    wire                     found, found_flush;
    wire [31:0]              found_t;
    wire [24:0]              found_corr;
    wire signed [24:0]       found_sumv;
    wire [8:0]               found_rssi;

    wire                     rssi_v;
    wire [8:0]               in_rssi;
    wire [16:0]              rssi_sum;
    wire _unused_rssi = &{1'b0, rssi_v, rssi_sum};
    rx_rssi_window u_rssi (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_mag(in_mag),
        .out_valid(rssi_v), .out_sum(rssi_sum), .out_rssi(in_rssi));

    le1m_rx_sync #(.HIST_W(HIST_W), .EXT_HIST(1)) u_sync (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_s(19'sd0), .ext_hv(hv), .in_rssi(in_rssi),
        .access_address(access_address), .flush(rx_flush), .pkt_done(pkt_done),
        .n_cnt(n_cnt), .hist(hist),
        .found(found), .found_flush(found_flush), .found_t(found_t),
        .found_corr(found_corr), .found_sumv(found_sumv), .found_rssi(found_rssi));

    le1m_rx_pkt #(.HIST_W(HIST_W)) u_pkt (
        .clk(clk), .rst_n(rst_n),
        .found(found), .found_flush(found_flush), .found_t(found_t),
        .found_corr(found_corr), .found_sumv(found_sumv), .found_rssi(found_rssi),
        .n_cnt(n_cnt), .hist(hist), .flush(rx_flush),
        .access_address(access_address), .crc_init(crc_init),
        .dewhiten_en(dewhiten_en), .chan(chan),
        .ev_valid(ev_valid), .ev_kind(ev_kind), .ev_index(ev_index), .ev_value(ev_value),
        .done(pkt_done), .crc_ok(pkt_crc_ok), .rssi_valid(rssi_valid), .rssi_lin(rssi_lin),
        .agc_hold(agc_hold), .lag_overrun(lag_overrun));
endmodule
