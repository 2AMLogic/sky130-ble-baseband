// 802.15.4 receive backend. The RSSI window, the despreader, synchronizer and
// packet engine consume the 4-sample integrator output and its history.
//
// The window is the shared rx_rssi_window (model: le1m_rx._rssi) at STAGES = 2,
// on the backend's own in_valid and in_mag: a sample's scaled RSSI stands from
// the second clk after its strobe, the cycle the despreader reports that
// sample, so it is the value the packet engine captures on `found`. The
// despreader itself carries no RSSI state here (oqpsk_rx_corr EXT_RSSI = 1).
//
// One packet per capture, as the model: after the SFD the engine decodes one
// packet (or runs to rx_flush), then stays quiet until rst_n. Trace taps
// (`ev_*`) and `rssi_lin` carry the 0007 records the model emits (sync, octet,
// tbound, crc, rssi) with the model's sample index, as in oqpsk_rx. There is
// no `cfo` tap: the model makes no offset estimate.
module oqpsk_rx_be (
    input  wire              clk,
    input  wire              rst_n,           // active-low synchronous reset

    input  wire              in_valid,
    input  wire signed [17:0] in_g,
    input  wire [124*18-1:0] ghp,
    input  wire        [8:0] in_mag,          // RSSI magnitude for this integrated sample

    // end of capture: pulse at least 24 clk after the last rx_valid
    // (chip sum 1 + correlators 2 follow the CORDIC)
    input  wire              rx_flush,

    // front-end hooks
    output wire              agc_hold,
    output wire              rssi_valid,
    output wire [8:0]        rssi_lin,        // the model's linear RSSI, valid with rssi_valid

    // packet status
    output wire              pkt_done,        // one-cycle pulse when the packet (or what the capture held) ended
    output wire              pkt_synced,      // sticky: an SFD was found
    output wire              pkt_crc_ok,      // valid after pkt_done, FCS check passed

    // trace taps
    output wire              ev_valid,
    output wire [3:0]        ev_kind,         // 2 sync, 3 tbound, 5 crc, 6 rssi, 7 octet
    output wire [31:0]       ev_index,
    output wire [23:0]       ev_value
);
    wire              rssi_v;
    wire [16:0]       rssi_sum;
    wire [8:0]        c_rssi;
    rx_rssi_window #(.STAGES(2)) u_rssi (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_mag(in_mag),
        .out_valid(rssi_v), .out_sum(rssi_sum), .out_rssi(c_rssi));

    wire              c_valid;
    wire [31:0]       c_n;
    wire [22:0]       c_corr0;
    wire [1:0]        c_prev_step;
    wire [3:0]        c_best;
    wire              c_ok;
    wire [16:0]       c_rsum;
    wire _unused_rssi = &{1'b0, rssi_v, rssi_sum, c_rsum};
    oqpsk_rx_corr #(.EXT_HIST(1), .EXT_RSSI(1)) u_corr (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_g(in_g), .ext_ghp(ghp), .in_mag(9'd0),
        .o_valid(c_valid), .o_n(c_n), .o_corr0(c_corr0), .o_prev_step(c_prev_step),
        .o_best(c_best), .o_ok(c_ok), .o_rsum(c_rsum));

    wire found;
    oqpsk_rx_sync u_sync (
        .clk(clk), .rst_n(rst_n), .c_valid(c_valid), .c_best(c_best), .c_ok(c_ok),
        .c_corr0(c_corr0), .found(found));

    oqpsk_rx_pkt u_pkt (
        .clk(clk), .rst_n(rst_n),
        .c_valid(c_valid), .c_n(c_n), .c_prev_step(c_prev_step), .c_best(c_best), .c_rssi(c_rssi),
        .found(found), .flush(rx_flush),
        .ev_valid(ev_valid), .ev_kind(ev_kind), .ev_index(ev_index), .ev_value(ev_value),
        .pkt_done(pkt_done), .pkt_synced(pkt_synced), .pkt_crc_ok(pkt_crc_ok),
        .rssi_valid(rssi_valid), .rssi_lin(rssi_lin), .agc_hold(agc_hold));
endmodule
