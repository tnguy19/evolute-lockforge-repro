module log2_s(input [23:0] x, output reg [14:0] y);
  integer i; reg [4:0] e; reg [23:0] m;
  always @(*) begin
    e = 0;
    for (i = 0; i < 24; i = i + 1) if (x[i]) e = i;
    m = x << (23 - e);
    y = {e, m[22:13]};
  end
endmodule
