// Fault injection: shows whether a check notices a deviation (.claude/skills/false-pass/inject.md).
// Off unless the run has the plusarg +UVM_INJECT, which only wsim_oeda accepts:
//
//   +UVM_INJECT=<mod>.mon:field:<n>:<field>:<hex>   item <n> of the monitor of <mod> leaves it with a wrong value
//   +UVM_INJECT=<mod>.mon:drop:<n>                  ... does not leave it
//   +UVM_INJECT=<mod>.mon:dup:<n>                   ... leaves it twice
//   +UVM_INJECT=<mod>.rsp:field:<n>:<field>:<hex>   response <n> of the driver of <mod> goes back with a wrong value
//
// <n> counts from 1 per monitor or driver instance, or is "all". <field> needs its `uvm_field_* line in the item.
// The object itself is changed, no copy: a copy would lose every field without a `uvm_field_* line.
class fault_inject;

   static bit             is_read;
   static string          point, kind, field;    // point: <mod>.mon or <mod>.rsp, "" = off
   static int unsigned    nth;                   // 0 = all
   static uvm_bitstream_t value;
   static int unsigned    seen[string];          // items per instance
   static int unsigned    n_applied;             // base_env prints it

   static function void read_plusarg();
      string arg, part[$];
      is_read = 1;
      if (!$value$plusargs("UVM_INJECT=%s", arg)) return;
      uvm_split_string(arg, ":", part);
      if (part.size() != ((part.size() > 1 && part[1] == "field") ? 5 : 3)
          || (part[2] != "all" && part[2].atoi() < 1)
          || (part[1] == "field" && $sscanf(part[4], "%h", value) != 1)) begin
         uvm_report_fatal("INJECT", {"cannot read +UVM_INJECT=", arg});
         return;
      end
      point = part[0];
      kind  = part[1];
      nth   = (part[2] == "all") ? 0 : part[2].atoi();
      if (kind == "field") field = part[3];
   endfunction

   // is the fault meant for the object that passes here now?
   static function bit due(string here, uvm_component at);
      string path = {at.get_full_name(), " ", here};
      if (!is_read) read_plusarg();
      if (point == "" || point != here) return 0;
      if (!seen.exists(path)) seen[path] = 0;
      seen[path]++;
      return nth == 0 || nth == seen[path];
   endfunction

   static function void applied(uvm_component at, string what);
      n_applied++;
      if (n_applied <= 3)
         uvm_report_info("INJECT", $sformatf("applied: %s %s", at.get_full_name(), what), UVM_NONE);
   endfunction

   static function void set_field(uvm_component at, uvm_object o);
      uvm_object   intact = o.clone();
      uvm_comparer quiet  = new();
      quiet.show_max = 0;
      o.set_int_local(field, value);
      if (!intact.compare(o, quiet)) applied(at, $sformatf("%s = 'h%0h", field, value));
   endfunction

   // the driver calls it between do_drive and item_done
   static function void rsp(string mod, uvm_component at, uvm_object o);
      if (due({mod, ".rsp"}, at) && kind == "field") set_field(at, o);
   endfunction

endclass : fault_inject


// The port through which a monitor sends its items. Everything connected to it sees the fault: the scoreboard of the
// module, a reference model, the scoreboards above it. Without the plusarg it is a plain uvm_analysis_port.
class fault_port #(type T = uvm_object) extends uvm_analysis_port #(T);

   string        mod;
   uvm_component owner;

   function new(string name, uvm_component parent);
      super.new(name, parent);
      owner = parent;
   endfunction

   static function fault_port #(T) make(string name, uvm_component parent, string mod);
      make = new(name, parent);
      make.mod = mod;
   endfunction

   virtual function void write(input T t);
      if (fault_inject::due({mod, ".mon"}, owner)) begin
         if (fault_inject::kind == "drop") begin
            fault_inject::applied(owner, "item dropped");
            return;
         end
         if (fault_inject::kind == "dup") begin
            fault_inject::applied(owner, "item sent twice");
            super.write(t);
         end
         else fault_inject::set_field(owner, t);
      end
      super.write(t);
   endfunction

endclass : fault_port
