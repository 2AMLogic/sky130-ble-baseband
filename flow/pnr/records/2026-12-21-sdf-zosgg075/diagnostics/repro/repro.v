`timescale 1ns/1ps
module top;
  reg a = 0, b = 0, c = 0, d = 0, e = 0;
  `ifdef SCALAR
  wire ev3;
  `elsif W00
  wire [0:0] ev;
  `elsif SECOND
  wire [3:0] ev;
  wire out2;
  `else
  wire [3:0] ev;
  `endif
  wire out1;
  `ifdef SCALAR
  repro_nand3 \u_host/_6_  (.A(a), .B(b), .C(c), .Y(ev3));
  repro_a21o \u_host/u_irq/_093_  (.A1(d), .A2(e), .B1(ev3), .X(out1));
  `elsif W00
  repro_nand3 \u_host/_6_  (.A(a), .B(b), .C(c), .Y(ev[0]));
  repro_a21o \u_host/u_irq/_093_  (.A1(d), .A2(e), .B1(ev[0]), .X(out1));
  `elsif SECOND
  repro_nand3 \u_host/_6_  (.A(a), .B(b), .C(c), .Y(ev[3]));
  repro_a21o \u_host/u_irq/_093_  (.A1(d), .A2(e), .B1(ev[3]), .X(out1));
  repro_inv \u_host/_7_  (.A(a), .Y(ev[0]));
  repro_inv \u_host/_8_  (.A(ev[0]), .Y(out2));
  `else
  repro_nand3 \u_host/_6_  (.A(a), .B(b), .C(c), .Y(ev[3]));
  repro_a21o \u_host/u_irq/_093_  (.A1(d), .A2(e), .B1(ev[3]), .X(out1));
  `endif
  initial begin
    $sdf_annotate("repro.sdf", top);
    #5 a = 1; b = 1; c = 1; d = 1; e = 1;
    #20 $display("out1=%b", out1);
    $finish;
  end
endmodule
