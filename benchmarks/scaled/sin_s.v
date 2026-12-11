module sin_s(input [11:0] x, output [12:0] y);
  wire [23:0] x2 = x * x;
  wire [35:0] x3 = x2 * x;
  wire [11:0] c = x3[35:24] / 6;
  assign y = {1'b0, x} - c;
endmodule
