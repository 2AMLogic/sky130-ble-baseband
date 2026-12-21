module baseband_top(a,d,clk,y,q);
input a,d,clk;
output y,q;
  sky130_fd_sc_hd__inv_1 inv (.A(a), .Y(y));
  sky130_fd_sc_hd__dfxtp_1 ff (.D(d), .CLK(clk), .Q(q));
endmodule
