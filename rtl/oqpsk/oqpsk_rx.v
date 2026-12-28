// 802.15.4 O-QPSK receive path: non-coherent demodulator, chip-rate
// despreader, preamble/SFD detect, PHR length parse and FCS check.
//
// Bit-exact with sim/model/oqpsk_rx.py (decisions 0003 and 0007): the same
// register widths, rounding and saturation, compared on the shared stimulus by
// sample index, not by clock cycle. Front-end signals follow
// spec/frontend-interface.md section 2.2 at the target operating point (8 Msps,
// 4 samples per chip); the 4 Msps fallback is not modelled and not supported.
// The block is strobe driven: it accepts one I/Q sample per `rx_valid`, with no
// minimum spacing, and has no back-pressure.
//
//   rx_i/rx_q -> FIR -> products -> CORDIC angle -> 4-sample chip sum
//             -> 16 correlators x 31 taps -> preamble/SFD search -> packet engine
//
// Everything after the integrated-sample history is `oqpsk_rx_be` (rtl/oqpsk/oqpsk_rx_be.v): the
// same backend baseband_top instantiates beside the one discriminator and
// CORDIC it shares with the LE 1M receiver, so this standalone wrapper and the
// integrated top wire the stages identically.
//
// The channel FIR is the shared rx_fir (rtl/le1m_rx/rx_fir.v) at MODE 1, where
// the LE 1M chain uses MODE 0: one module for the two PHYs' symmetric folded
// channel filters and their RSSI magnitude. The discriminator products and the
// CORDIC are the LE 1M receiver's modules, instantiated unchanged
// (rtl/le1m_rx/le1m_rx_disc.v, le1m_rx_cordic.v): the
// model shares le1m_rx.discriminate between the two PHYs. The chip integrator
// is the shared rx_moving_sum (rtl/le1m_rx/rx_moving_sum.v), at N=4 where the
// LE 1M chain uses N=8: the model's le1m_rx.integrate is the same sliding
// sum at either window length. The standalone wrapper owns its integrator
// and integrated-sample history (rx_sample_hist); baseband_top shares both
// across PHYs and drives the same backend. The 320-sample RSSI window is the
// shared rx_rssi_window too (the model's oqpsk_rx calls le1m_rx._rssi), in
// the backend at the two-stage depth of the correlator results. Everything
// else after the chip sum is new.
//
// One packet per capture, as the model: after the SFD the engine decodes one
// packet (or runs to rx_flush), then stays quiet until rst_n.
//
// Trace taps (`ev_*`) carry the 0007 records the model emits (sync, octet,
// tbound, crc, rssi) with the model's sample index. They are a verification
// port; nothing downstream needs them. `ev_kind`: 2 sync, 3 tbound, 5 crc,
// 6 rssi, 7 octet. The `gain` tap is an echo of the stimulus and is not
// produced here. There is no `cfo` tap: the model makes no offset estimate.
//
// Not in this block (separate items): the AGC policy (agc_gain is held at
// mid-scale and never written), host interface and FIFOs, auto-ACK and address
// filtering (rtl/mac/), and synthesis/timing closure.
module oqpsk_rx (
    input  wire              clk,
    input  wire              rst_n,           // active-low synchronous reset

    // front end, spec/frontend-interface.md 2.2
    input  wire signed [7:0] rx_i,
    input  wire signed [7:0] rx_q,
    input  wire              rx_valid,
    input  wire              rx_sat,
    output wire [5:0]        agc_gain,
    output wire              agc_gain_we,
    input  wire              agc_settled,
    output wire              agc_hold,
    output wire              rssi_valid,
    output wire [7:0]        rssi,            // placeholder: rssi_lin saturated to 8 bits
    output wire [8:0]        rssi_lin,        // the model's linear RSSI, valid with rssi_valid

    // end of capture: pulse at least 24 clk after the last rx_valid
    // (FIR 1 + products 1 + CORDIC 13 + chip sum 1 + correlators 2 = pipeline depth 18)
    input  wire              rx_flush,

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
    // --- front-end hooks ---------------------------------------------------
    assign agc_gain    = 6'd32;
    assign agc_gain_we = 1'b0;
    wire _unused_fe = &{1'b0, rx_sat, agc_settled};

    wire [8:0] rssi_lin_w;
    assign rssi_lin = rssi_lin_w;
    assign rssi     = (rssi_lin_w > 9'd255) ? 8'd255 : rssi_lin_w[7:0];

    // --- stages ------------------------------------------------------------
    wire              fir_v;
    wire signed [8:0] fir_i, fir_q;
    wire        [8:0] fir_mag;
    rx_fir #(.MODE(1)) u_fir (
        .clk(clk), .rst_n(rst_n), .in_valid(rx_valid), .in_i(rx_i), .in_q(rx_q), .phy(1'b1),
        .out_valid(fir_v), .out_i(fir_i), .out_q(fir_q), .out_mag(fir_mag));

    wire               dsc_v;
    wire signed [18:0] dsc_re, dsc_im;
    wire        [8:0]  dsc_mag;
    le1m_rx_disc u_disc (
        .clk(clk), .rst_n(rst_n), .in_valid(fir_v), .in_i(fir_i), .in_q(fir_q), .in_mag(fir_mag),
        .out_valid(dsc_v), .out_re(dsc_re), .out_im(dsc_im), .out_mag(dsc_mag));

    wire               cor_v;
    wire signed [15:0] cor_angle;
    wire        [8:0]  cor_mag;
    le1m_rx_cordic #(.SIDE_W(9)) u_cordic (
        .clk(clk), .rst_n(rst_n), .in_valid(dsc_v), .in_x(dsc_re), .in_y(dsc_im), .in_side(dsc_mag),
        .out_valid(cor_v), .out_angle(cor_angle), .out_side(cor_mag));

    wire               int_v;
    wire signed [17:0] int_s;
    wire        [8:0]  int_mag;
    wire [124*18-1:0] ghp;
    rx_moving_sum #(.N(4), .SIDE_W(9)) u_integ (
        .clk(clk), .rst_n(rst_n), .use_alt(1'b0), .in_valid(cor_v), .in_f(cor_angle), .in_side(cor_mag),
        .out_valid(int_v), .out_sum(int_s), .out_side(int_mag));
    rx_sample_hist #(.DEPTH(124), .W(18)) u_hist (
        .clk(clk), .in_valid(int_v), .in_sample(int_s), .hist(ghp));

    oqpsk_rx_be u_be (
        .clk(clk), .rst_n(rst_n), .in_valid(int_v), .in_g(int_s), .ghp(ghp), .in_mag(int_mag),
        .rx_flush(rx_flush),
        .pkt_done(pkt_done), .pkt_synced(pkt_synced), .pkt_crc_ok(pkt_crc_ok),
        .agc_hold(agc_hold), .rssi_valid(rssi_valid), .rssi_lin(rssi_lin_w),
        .ev_valid(ev_valid), .ev_kind(ev_kind), .ev_index(ev_index), .ev_value(ev_value));
endmodule
