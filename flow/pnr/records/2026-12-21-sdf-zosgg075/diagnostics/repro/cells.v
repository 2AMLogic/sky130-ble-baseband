`timescale 1ns/1ps
module repro_nand3 (output Y, input A, B, C);
  assign Y = ~(A & B & C);
  specify
    (A => Y) = (0.0, 0.0);
    (B => Y) = (0.0, 0.0);
    (C => Y) = (0.0, 0.0);
  endspecify
endmodule
module repro_a21o (output X, input A1, A2, B1);
  assign X = (A1 & A2) | B1;
  specify
    (A1 => X) = (0.0, 0.0);
    (A2 => X) = (0.0, 0.0);
    (B1 => X) = (0.0, 0.0);
  endspecify
endmodule
module repro_inv (output Y, input A);
  assign Y = ~A;
  specify
    (A => Y) = (0.0, 0.0);
  endspecify
endmodule
