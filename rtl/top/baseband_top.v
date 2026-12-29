// Baseband top: LE 1M + IEEE 802.15.4 O-QPSK baseband with hardware lower MAC.
// Ports are those of spec/frontend-interface.md (sections 1-4: RX table 2.2, TX
// table 3.2, mode control 4) and spec/host-interface.md (section 1 APB4 slave,
// section 3 `irq`), by name. Nothing is added, renamed or dropped.
//
// Integration (rtl/top/README.md has the choices and what is not done):
//   host_top        APB registers, FIFOs, descriptors, interrupts, timestamps
//   bb_timing_regs  0x080 window: ACK / response enable, trigger compare and arm
//   bb_ctrl         STATE, fe_* sequencing, TX start check
//   bb_rx_adapt     receiver trace taps -> octets, descriptor, filters
//   bb_tx_path      FIFO / ACK frame -> le1m_tx or oqpsk_tx
//   mac_*           T_IFS response, auto-ACK, ACK wait, trigger
//   rx_fir, le1m_rx_disc, le1m_rx_cordic, le1m_rx_be, oqpsk_rx_be
//                        the two receivers, stage by stage rather than through
//                        the standalone le1m_rx / oqpsk_rx: the FIR, discriminator
//                        and CORDIC are one chain shared by the PHYs (they never
//                        run together); only the selected PHY gets samples
//
// CLK_MHZ is the clock in MHz (32 target, 16 fallback); the lower-MAC counts are
// derived from it. The L_DIG counts are the measured L_rx + L_tx of this
// integrated top at 32 MHz, from the group-delay-corrected air end (CM-A
// packet_stop - 16 samples, sim/channel/cm_a.py) to the input of the first
// tx_valid word, from `make test-top` (rtl/top/README.md "L_DIG_CYCLES");
// decision 0010 ratifies L_DIG_CYCLES as exactly this L_rx + L_tx fire-early
// amount. At the 16 MHz fallback override all three parameters; the measured
// L_DIG values are in verification/top/top_config.py (RTL simulation only).
module baseband_top #(
    parameter integer CLK_MHZ          = 32,
    parameter integer LE_L_DIG_CYCLES  = 74,
    parameter integer OQ_L_DIG_CYCLES  = 41,
    parameter integer FIFO_DEPTH       = 288
) (
    input  wire        clk,
    input  wire        rst_n,

    // RX path (frontend-interface.md 2.2)
    input  wire signed [7:0] rx_i,
    input  wire signed [7:0] rx_q,
    input  wire        rx_valid,
    input  wire        rx_sat,
    output wire [5:0]  agc_gain,
    output wire        agc_gain_we,
    input  wire        agc_settled,
    output wire        agc_hold,
    output wire        rssi_valid,
    output wire [7:0]  rssi,

    // TX path (frontend-interface.md 3.2)
    output wire signed [7:0] tx_dev,
    output wire        tx_valid,
    output wire        tx_active,

    // mode control (frontend-interface.md 4)
    output wire        fe_rx_en,
    output wire        fe_tx_en,
    output wire [6:0]  fe_chan,
    output wire        fe_chan_we,
    output wire        fe_phy,
    input  wire        fe_ready,

    // APB4 slave (host-interface.md 1) and interrupt (3)
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [11:0] PADDR,
    input  wire [31:0] PWDATA,
    input  wire [3:0]  PSTRB,
    output wire [31:0] PRDATA,
    output wire        PREADY,
    output wire        PSLVERR,
    output wire        irq
);
    // ---- APB split: 0x080..0x0BF is served here, the rest by host_top ----------
    wire sel_t = PSEL && (PADDR[11:6] == 6'b000010);
    wire [31:0] h_prdata, t_prdata;
    wire        h_pready, h_pslverr;
    assign PRDATA  = sel_t ? t_prdata : h_prdata;
    assign PREADY  = sel_t ? 1'b1 : h_pready;
    assign PSLVERR = sel_t ? 1'b0 : h_pslverr;

    // ---- wires ---------------------------------------------------------------------
    wire        ctrl_enable, ctrl_phy, cmd_tx_start, cmd_rx_start, cmd_abort;
    wire [6:0]  ctrl_chan;
    wire [2:0]  state_i;
    wire [31:0] cfg_access_addr;
    wire [23:0] cfg_crc_init;
    wire [5:0]  cfg_whiten_ch;
    wire [47:0] cfg_own_addr;
    wire [1:0]  cfg_own_addr_type;
    wire [15:0] cfg_pan_id, cfg_short_addr;
    wire [63:0] cfg_ext_addr;
    wire        cfg_frame_pending, cfg_promiscuous;
    wire [8:0]  tx_length, tx_level;
    wire        tx_pop, tx_empty;
    wire [7:0]  tx_rdata;
    wire        rx_push, rx_full, rx_commit, rx_rollback, desc_push, desc_full;
    wire [7:0]  rx_wdata;
    wire [8:0]  desc_len;
    wire [4:0]  desc_flags;
    wire        ev_sync, ev_end, ev_done_ok, ev_done_bad, ev_overflow;
    wire        tx_first, tx_fin, tx_fail, tx_refused;
    wire        ack_sent_ev, ack_timeout_ev, response_sent_ev, trigger_ev;
    wire [7:0]  fe_rssi;

    wire phy = fe_phy;

    // ---- control -------------------------------------------------------------------
    wire rx_run, tx_begin, tx_ack_mode, abort_o;
    wire resp_pending, after_tx_rx;
    wire resp_tx_req, ack_tx_req, trig_start_tx, trig_start_rx;

    bb_ctrl u_ctrl (
        .clk(clk), .rst_n(rst_n),
        .ctrl_enable(ctrl_enable), .ctrl_phy(ctrl_phy), .ctrl_chan(ctrl_chan),
        .cmd_tx_start(cmd_tx_start), .cmd_rx_start(cmd_rx_start), .cmd_abort(cmd_abort),
        .fe_ready(fe_ready), .fe_rx_en(fe_rx_en), .fe_tx_en(fe_tx_en), .fe_chan(fe_chan),
        .fe_chan_we(fe_chan_we), .fe_phy(fe_phy),
        .resp_tx_req(resp_tx_req), .ack_tx_req(ack_tx_req),
        .trig_start_tx(trig_start_tx), .trig_start_rx(trig_start_rx),
        .resp_pending(resp_pending), .after_tx_rx(after_tx_rx),
        .rx_end(ev_end), .tx_fin(tx_fin), .tx_fail(tx_fail), .tx_length(tx_length), .tx_level(tx_level),
        .rx_run(rx_run), .tx_begin(tx_begin), .tx_ack_mode(tx_ack_mode),
        .tx_refused(tx_refused), .abort_o(abort_o), .state_i(state_i));

    wire phy_rst_n = rst_n & ~abort_o;

    // ---- receivers -----------------------------------------------------------------
    // rx_flush: the capture ended. Samples arrive at most every 4 clk, so 64 idle
    // clk after the last one (the pipelines need 16 / 24) marks the end.
    reg [6:0] idle_cnt;
    reg       rx_flush;
    always @(posedge clk) begin
        rx_flush <= 1'b0;
        if (!rx_run || rx_valid) idle_cnt <= 7'd0;
        else if (idle_cnt != 7'd127) begin
            idle_cnt <= idle_cnt + 7'd1;
            if (idle_cnt == 7'd64) rx_flush <= 1'b1;
        end
    end

    wire rxv    = rx_valid & rx_run;
    wire le_rst = phy_rst_n & rx_run & ~phy;
    wire oq_rst = phy_rst_n & rx_run & phy;
    wire rx_rst = phy_rst_n & rx_run;        // the shared stages: whichever PHY is selected

    wire       le_agc_hold, oq_agc_hold, le_rssi_v, oq_rssi_v;
    wire [8:0] le_rssi_lin, oq_rssi_lin;
    wire       le_done, le_crc_ok, le_lag, oq_done, oq_synced, oq_crc_ok;
    wire       le_ev_v, oq_ev_v;
    wire [3:0] le_ev_k, oq_ev_k;
    wire [31:0] le_ev_i, oq_ev_i;       // sample indices: trace only
    wire [23:0] le_ev_val, oq_ev_val;

    // One receiver front end, not two. The standalone le1m_rx and oqpsk_rx each
    // instantiate their own FIR (rx_fir at MODE 0 and MODE 1) plus le1m_rx_disc
    // and le1m_rx_cordic, but the PHYs are exclusive (fe_phy only changes in
    // S_IDLE, where rx_run is low), so here one rx_fir at MODE 2 -- the FIR of
    // the selected PHY over one history -- feeds one shared discriminator +
    // CORDIC, all reset with the capture. During an LE capture rx_rst equals
    // le_rst and the 15.4 backend sits in reset; during a 15.4 capture rx_rst
    // equals oq_rst and the LE one does. Every stage therefore sees the inputs
    // and reset edges the standalone wrapper gives it, cycle for cycle.
    wire              fir_v;
    wire signed [8:0] fir_i, fir_q;
    wire        [8:0] fir_mag;
    rx_fir #(.MODE(2)) u_rx_fir (
        .clk(clk), .rst_n(rx_rst), .in_valid(rxv), .in_i(rx_i), .in_q(rx_q), .phy(phy),
        .out_valid(fir_v), .out_i(fir_i), .out_q(fir_q), .out_mag(fir_mag));

    wire               dsc_v;
    wire signed [18:0] dsc_re, dsc_im;
    wire        [8:0]  dsc_mag;
    le1m_rx_disc u_rx_disc (
        .clk(clk), .rst_n(rx_rst), .in_valid(fir_v), .in_i(fir_i), .in_q(fir_q), .in_mag(fir_mag),
        .out_valid(dsc_v), .out_re(dsc_re), .out_im(dsc_im), .out_mag(dsc_mag));

    wire               cor_v;
    wire signed [15:0] cor_angle;
    wire        [8:0]  cor_mag;
    le1m_rx_cordic #(.SIDE_W(9)) u_rx_cordic (
        .clk(clk), .rst_n(rx_rst), .in_valid(dsc_v), .in_x(dsc_re), .in_y(dsc_im), .in_side(dsc_mag),
        .out_valid(cor_v), .out_angle(cor_angle), .out_side(cor_mag));

    localparam LE_DEPTH = 313, OQ_DEPTH = 124;
    wire               int_v;
    wire signed [18:0] int_s;
    wire        [8:0]  int_mag;
    wire [LE_DEPTH*19-1:0] rx_hist;
    wire [OQ_DEPTH*18-1:0] oq_hist;
    rx_moving_sum #(.N(8), .N_ALT(4), .SIDE_W(9)) u_rx_integ (
        .clk(clk), .rst_n(rx_rst), .use_alt(phy), .in_valid(cor_v), .in_f(cor_angle), .in_side(cor_mag),
        .out_valid(int_v), .out_sum(int_s), .out_side(int_mag));
    rx_sample_hist #(.DEPTH(LE_DEPTH), .W(19)) u_rx_hist (
        .clk(clk), .in_valid(int_v), .in_sample(int_s), .hist(rx_hist));

    // Four signed 16-bit angles fit in 18 bits. Drop the sign extension
    // from each word, including the departing tap at g[n-124].
    genvar d;
    for (d = 0; d < OQ_DEPTH; d = d + 1) begin : oq_history_words
        assign oq_hist[d*18 +: 18] = rx_hist[d*19 +: 18];
    end

    le1m_rx_be u_le_be (
        .clk(clk), .rst_n(le_rst), .in_valid(int_v & ~phy), .hv(rx_hist), .in_mag(int_mag),
        .access_address(cfg_access_addr), .crc_init(cfg_crc_init), .dewhiten_en(1'b1),
        .chan(cfg_whiten_ch), .rx_flush(rx_flush),
        .pkt_done(le_done), .pkt_crc_ok(le_crc_ok), .lag_overrun(le_lag),
        .agc_hold(le_agc_hold), .rssi_valid(le_rssi_v), .rssi_lin(le_rssi_lin),
        .ev_valid(le_ev_v), .ev_kind(le_ev_k), .ev_index(le_ev_i), .ev_value(le_ev_val));

    oqpsk_rx_be u_oq_be (
        .clk(clk), .rst_n(oq_rst), .in_valid(int_v & phy), .in_g(int_s[17:0]), .ghp(oq_hist), .in_mag(int_mag),
        .rx_flush(rx_flush),
        .pkt_done(oq_done), .pkt_synced(oq_synced), .pkt_crc_ok(oq_crc_ok),
        .agc_hold(oq_agc_hold), .rssi_valid(oq_rssi_v), .rssi_lin(oq_rssi_lin),
        .ev_valid(oq_ev_v), .ev_kind(oq_ev_k), .ev_index(oq_ev_i), .ev_value(oq_ev_val));

    // Neither receiver implements an AGC policy: gain mid-scale, never written.
    assign agc_gain    = 6'd32;
    assign agc_gain_we = 1'b0;
    assign agc_hold    = phy ? oq_agc_hold : le_agc_hold;
    assign rssi_valid  = phy ? oq_rssi_v : le_rssi_v;
    // rssi is the selected PHY's linear RSSI saturated to 8 bits (until the dB
    // mapping is specified), as in the standalone receivers.
    wire [8:0] rssi_lin = phy ? oq_rssi_lin : le_rssi_lin;
    wire [7:0] rssi_sat = (rssi_lin > 9'd255) ? 8'd255 : rssi_lin[7:0];
    // verilator lint_off SYNCASYNCNET
    reg [7:0] rssi_q;                   // held until the next packet's RSSI
    always @(posedge clk) begin
        if (!rst_n) rssi_q <= 8'd0;
        else if (rssi_valid) rssi_q <= rssi_sat;
    end
    // verilator lint_on SYNCASYNCNET
    assign rssi    = rssi_q;
    assign fe_rssi = rssi_q;

    // ---- RX adapter ----------------------------------------------------------------
    wire fcs_ok, accept, ack_eligible, is_ack, ack_req;
    wire [7:0] seq;
    wire ack_pending;
    bb_rx_adapt u_rxa (
        .clk(clk), .rst_n(rx_run & phy_rst_n), .phy(phy),
        .ev_valid(phy ? oq_ev_v : le_ev_v), .ev_kind(phy ? oq_ev_k : le_ev_k),
        .ev_value(phy ? oq_ev_val : le_ev_val),
        .pkt_done(phy ? oq_done : le_done), .pkt_crc_ok(phy ? oq_crc_ok : le_crc_ok),
        .rx_full(rx_full), .desc_full(desc_full), .rx_push(rx_push), .rx_wdata(rx_wdata),
        .rx_commit(rx_commit), .rx_rollback(rx_rollback),
        .desc_push(desc_push), .desc_len(desc_len), .desc_flags(desc_flags),
        .ev_sync(ev_sync), .ev_end(ev_end), .ev_done_ok(ev_done_ok), .ev_done_bad(ev_done_bad),
        .ev_overflow(ev_overflow), .ack_pending(ack_pending),
        .cfg_access_addr(cfg_access_addr), .cfg_own_addr(cfg_own_addr),
        .cfg_own_addr_type(cfg_own_addr_type[0]), .cfg_pan_id(cfg_pan_id),
        .cfg_short_addr(cfg_short_addr), .cfg_ext_addr(cfg_ext_addr),
        .cfg_promiscuous(cfg_promiscuous),
        .fcs_ok(fcs_ok), .accept(accept), .ack_eligible(ack_eligible), .is_ack(is_ack),
        .ack_req(ack_req), .seq(seq));

    // ---- TX path -------------------------------------------------------------------
    wire [7:0] ack_seq;
    wire       ack_fp, tx_expect_ack, tx_busy;
    bb_tx_path #(.SAMPLE_CLKS(CLK_MHZ == 32 ? 2'd0 : 2'd2)) u_txp (
        .clk(clk), .rst_n(phy_rst_n), .phy(phy), .begin_tx(tx_begin), .ack_mode(tx_ack_mode),
        .ack_seq(ack_seq), .ack_fp(ack_fp),
        .cfg_access_addr(cfg_access_addr), .cfg_crc_init(cfg_crc_init),
        .cfg_whiten_ch(cfg_whiten_ch), .tx_length(tx_length), .tx_empty(tx_empty),
        .tx_rdata(tx_rdata), .tx_pop(tx_pop),
        .tx_dev(tx_dev), .tx_valid(tx_valid), .tx_active(tx_active), .tx_fin(tx_fin),
        .tx_first(tx_first), .tx_fail(tx_fail), .tx_expect_ack(tx_expect_ack), .busy(tx_busy));

    reg fail_q;
    always @(posedge clk) fail_q <= tx_fail;
    wire tx_error_ev = tx_refused | (tx_fail & ~fail_q);

    // ---- lower MAC -----------------------------------------------------------------
    wire t_ack_en, t_resp_en, t_crc_gate, t_arm, t_cancel, t_mode_tx, trig_armed;
    wire [31:0] t_cmp;
    wire [31:0] unused_tick;
    wire [4:0]  unused_sub;
    // the one 1 us timebase: host_timestamp's counter, read by the host at
    // TS_TICK / TS_SUB; the trigger compares against it (mac_trigger EXT_TS)
    wire [31:0] host_ts_tick;
    wire [4:0]  host_ts_sub;
    bb_timing_regs u_treg (
        .clk(clk), .rst_n(rst_n), .sel(sel_t), .penable(PENABLE), .pwrite(PWRITE),
        .paddr(PADDR), .pwdata(PWDATA), .pstrb(PSTRB), .prdata(t_prdata),
        .ack_en(t_ack_en), .resp_en(t_resp_en), .crc_gate(t_crc_gate), .trig_cmp(t_cmp),
        .trig_arm(t_arm), .trig_cancel(t_cancel), .trig_mode_tx(t_mode_tx),
        .trig_armed(trig_armed));

    mac_trigger #(.EXT_TS(1)) u_trig (
        .clk(clk), .rst_n(rst_n), .trig_arm(t_arm), .trig_cancel(t_cancel | cmd_abort),
        .trig_cmp(t_cmp), .trig_mode_tx(t_mode_tx), .ext_tick(host_ts_tick), .ext_sub(host_ts_sub),
        .ts_tick(unused_tick), .ts_sub(unused_sub),
        .trig_armed(trig_armed), .trig_fire(trigger_ev),
        .trig_start_tx(trig_start_tx), .trig_start_rx(trig_start_rx));

    wire ifs_after_tx, ifs_busy;
    mac_le_resp #(.TIFS_CYCLES(150 * CLK_MHZ), .L_DIG_CYCLES(LE_L_DIG_CYCLES)) u_resp (
        .clk(clk), .rst_n(rst_n), .resp_enable(t_resp_en & ~phy), .crc_gate_en(t_crc_gate),
        .rx_end(ev_end & ~phy), .rx_crc_ok(fcs_ok), .rx_accept(accept),
        .tx_end(tx_fin & ~phy), .abort_req(cmd_abort),
        .resp_tx_req(resp_tx_req), .ifs_after_tx(ifs_after_tx), .ifs_busy(ifs_busy));

    mac_ack_ctrl #(.TURNAROUND_CYCLES(192 * CLK_MHZ), .L_DIG_CYCLES(OQ_L_DIG_CYCLES)) u_ack (
        .clk(clk), .rst_n(rst_n), .ack_enable(t_ack_en & phy), .fp_bit(cfg_frame_pending),
        .rx_end(ev_end & phy), .rx_fcs_ok(fcs_ok), .rx_ack_req(ack_req), .rx_is_ack(is_ack),
        .rx_ack_eligible(ack_eligible), .rx_seq(seq), .abort_req(cmd_abort),
        .ack_tx_req(ack_tx_req), .ack_seq(ack_seq), .ack_fp(ack_fp), .ack_pending(ack_pending));

    wire ackwait_busy, ev_ack_received;
    mac_ackwait #(.ACKWAIT_CYCLES(864 * CLK_MHZ)) u_aw (
        .clk(clk), .rst_n(rst_n), .tx_frame_end(tx_fin & phy & ~tx_ack_mode),
        .tx_expect_ack(tx_expect_ack), .ack_rx(ev_end & phy & is_ack & fcs_ok),
        .abort_req(cmd_abort), .ackwait_busy(ackwait_busy), .ev_ack_received(ev_ack_received),
        .ev_ack_timeout(ack_timeout_ev));

    assign ack_sent_ev      = ack_tx_req;
    assign response_sent_ev = resp_tx_req;
    // the LE T_IFS timer also runs after a plain host TX; it only means "open RX"
    // when the timed response is enabled (TIMING_CTRL.RESP_EN)
    wire le_ifs = ifs_busy & t_resp_en & ~phy;
    assign resp_pending     = le_ifs | ack_pending;
    assign after_tx_rx      = le_ifs | ackwait_busy;

    // ---- host interface ------------------------------------------------------------
    host_top #(.FIFO_DEPTH(FIFO_DEPTH), .CLK_PER_US(CLK_MHZ)) u_host (
        .clk(clk), .rst_n_in(rst_n),
        .psel(PSEL & ~sel_t), .penable(PENABLE), .pwrite(PWRITE), .paddr(PADDR),
        .pwdata(PWDATA), .pstrb(PSTRB), .prdata(h_prdata), .pready(h_pready),
        .pslverr(h_pslverr), .irq(irq),
        .ctrl_enable(ctrl_enable), .ctrl_phy(ctrl_phy), .ctrl_chan(ctrl_chan),
        .cmd_tx_start(cmd_tx_start), .cmd_rx_start(cmd_rx_start), .cmd_abort(cmd_abort),
        .state_i(state_i),
        .cfg_access_addr(cfg_access_addr), .cfg_crc_init(cfg_crc_init),
        .cfg_whiten_ch(cfg_whiten_ch), .cfg_own_addr(cfg_own_addr),
        .cfg_own_addr_type(cfg_own_addr_type), .cfg_pan_id(cfg_pan_id),
        .cfg_short_addr(cfg_short_addr), .cfg_ext_addr(cfg_ext_addr),
        .cfg_frame_pending(cfg_frame_pending), .cfg_promiscuous(cfg_promiscuous),
        .tx_length(tx_length), .tx_level(tx_level), .tx_pop(tx_pop), .tx_rdata(tx_rdata),
        .tx_empty(tx_empty),
        .rx_push(rx_push), .rx_wdata(rx_wdata), .rx_commit(rx_commit),
        .rx_rollback(rx_rollback), .rx_full(rx_full),
        .desc_push(desc_push), .desc_len_in(desc_len), .desc_flags_in(desc_flags),
        .desc_full(desc_full),
        .rx_sync(ev_sync), .rx_end(ev_end), .rx_done_ok(ev_done_ok), .rx_done_bad(ev_done_bad),
        .rx_overflow(ev_overflow), .tx_start(tx_first), .tx_done(tx_fin), .tx_error(tx_error_ev),
        .ack_sent(ack_sent_ev), .ack_timeout(ack_timeout_ev), .response_sent(response_sent_ev),
        .trigger(trigger_ev),
        .fe_rssi(fe_rssi), .fe_agc_settled(agc_settled),
        .ts_tick(host_ts_tick), .ts_sub(host_ts_sub));

    wire _unused = &{1'b0, unused_tick, unused_sub, ifs_after_tx, ev_ack_received, le_lag,
                     oq_synced, le_ev_i, oq_ev_i, rx_sat, agc_settled, tx_busy, cfg_own_addr_type[1]};
endmodule
