// Integrated samples in strobe order. Word zero is the most recent sample.
// Each consumer qualifies its taps with its own count since capture reset.
module rx_sample_hist #(
    parameter DEPTH = 313,
    parameter W = 19
) (
    input  wire               clk,
    input  wire               in_valid,
    input  wire [W-1:0]       in_sample,
    output reg  [DEPTH*W-1:0] hist
);
    always @(posedge clk) begin
        if (in_valid)
            hist <= (hist << W) | {{(DEPTH-1)*W{1'b0}}, in_sample};
    end
endmodule
