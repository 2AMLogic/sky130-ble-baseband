// 802.15.4 O-QPSK receive backend: everything after the CORDIC angle,
// extracted from oqpsk_rx so baseband_top can share one discriminator and one
// CORDIC between the LE 1M and 802.15.4 receivers. The two are PHY-exclusive
// there (fe_phy only changes while no capture runs), so the second physical
// copy of those two stages was idle area. The standalone oqpsk_rx composes
// u_fir -> u_disc -> u_cordic -> u_be with this module unchanged in both uses.
//
//   angle -> 4-sample chip sum -> 16 correlators x 31 taps -> preamble/SFD search
//             -> packet engine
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
    input  wire signed [15:0] in_angle,       // CORDIC angle, full turn = 2^16
    input  wire        [8:0] in_mag,          // sideband (RSSI magnitude), passed along

    // end of capture: pulse at least 24 clk after the last rx_valid
    // (chip sum 1 + correlators 2 = backend pipeline depth)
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
    wire               int_v;
    wire signed [17:0] int_g;
    wire        [8:0]  int_mag;
    rx_moving_sum #(.N(4), .SIDE_W(9)) u_integ (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_f(in_angle), .in_side(in_mag),
        .out_valid(int_v), .out_sum(int_g), .out_side(int_mag));

    wire              c_valid;
    wire [31:0]       c_n;
    wire [22:0]       c_corr0;
    wire [1:0]        c_prev_step;
    wire [3:0]        c_best;
    wire              c_ok;
    wire [16:0]       c_rsum;
    oqpsk_rx_corr #(.SIDE_W(9)) u_corr (
        .clk(clk), .rst_n(rst_n), .in_valid(int_v), .in_g(int_g), .in_mag(int_mag),
        .o_valid(c_valid), .o_n(c_n), .o_corr0(c_corr0), .o_prev_step(c_prev_step),
        .o_best(c_best), .o_ok(c_ok), .o_rsum(c_rsum));

    wire found;
    oqpsk_rx_sync u_sync (
        .clk(clk), .rst_n(rst_n), .c_valid(c_valid), .c_best(c_best), .c_ok(c_ok),
        .c_corr0($signed(c_corr0)), .found(found));

    oqpsk_rx_pkt u_pkt (
        .clk(clk), .rst_n(rst_n),
        .c_valid(c_valid), .c_n(c_n), .c_prev_step(c_prev_step), .c_best(c_best), .c_rsum(c_rsum),
        .found(found), .flush(rx_flush),
        .ev_valid(ev_valid), .ev_kind(ev_kind), .ev_index(ev_index), .ev_value(ev_value),
        .pkt_done(pkt_done), .pkt_synced(pkt_synced), .pkt_crc_ok(pkt_crc_ok),
        .rssi_valid(rssi_valid), .rssi_lin(rssi_lin), .agc_hold(agc_hold));
endmodule
