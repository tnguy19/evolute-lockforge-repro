module arbiter_s(input [31:0] req, input [31:0] ptr, output reg [31:0] gnt, output any);
  integer i, j; reg done;
  assign any = |req;
  always @(*) begin
    gnt = 0; done = 0;
    for (i = 0; i < 32; i = i + 1)
      if (ptr[i])
        for (j = 0; j < 32; j = j + 1)
          if (!done && req[(i + j) % 32]) begin gnt[(i + j) % 32] = 1; done = 1; end
  end
endmodule
