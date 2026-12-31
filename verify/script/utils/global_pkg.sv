package global_pkg;

import uvm_pkg::*;
`include "uvm_macros.svh"
`include "global_enum.svh"

string report_id = "global_pkg";



//////////////////////////////////////////////////////////////////////////////////////
bit MON_CHECKS_ENABLE[string];   //Enables/Disables checking in monitor
bit MON_COVERAGE_ENABLE[string]; //Enables/Disables coverage in monitor
bit IF_CHECKS_ENABLE[string];    //Enables/Disables protocol checking in uvc interface
bit IF_COVERAGE_ENABLE[string];  //Enables/Disables coverage in uvc interface
bit SB_CHECKS_ENABLE[string];   //Enables/Disables checking in scoreboard

int unsigned N_SEQ_CHECKED;     //Comparisons done with `SEQ_CHECK_EQ, base_env prints the total at the end

// Define global parameter Here





endpackage : global_pkg

// A check inside a sequence or test (direct test): counted, X/Z in the actual value is a mismatch, a mismatch is a
// UVM_ERROR at the calling line. Use:  `SEQ_CHECK_EQ("CTRL after reset", rdata, 32'h0)
// ACT and EXP are evaluated twice: pass variables, no function with a side effect.
`define SEQ_CHECK_EQ(WHAT, ACT, EXP) \
  begin \
    global_pkg::N_SEQ_CHECKED++; \
    if ((ACT) !== (EXP)) \
      `uvm_error(get_type_name(), $sformatf("%s: got 'h%0h, expected 'h%0h", WHAT, ACT, EXP)) \
  end

