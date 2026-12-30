#!/usr/bin/env python3
################################################################################
#
# UVM Environment Auto Generation Script
# function: 
#       1. Support the invocation of gen_uvc to generate multiple modules
#       2. Generate a complete base_sequence template, including multi-module configuration
#       3. Generate a complete base_test template, including multi-module configuration
# Usage:
#       1.python gen_uvm_env.py --gcfg
#       2.python gen_uvm_env.py -c <config_file.json> --guvc [--dry-run]
#       3.python gen_uvm_env.py --guvc -c <config_file.json> --overwrite [--yes]   # rewrites existing uvc/<mod>/: hand edits are lost
# Generated files are developed further by hand. A rerun merges what changed in the generator output since
# the last run (its copy: .gen_base/) into them; an overlap is left for a person as <file>.gen-new (exit 3).
# Author: Mr Wang
################################################################################

import os
import sys
import json
import argparse
import re
import subprocess
import shutil
import contextlib
import io
import tempfile

# Every default path derives from this file's location, so the generator gives the same
# result from any working directory (it used to assume cwd == script/).
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VERIFY_DIR = os.path.dirname(os.path.dirname(SCRIPT_DIR))      # verify/script/env_tools -> verify

TOP_IF_SEQ_TASKS = '''    virtual task wait_cycles(input bit[31:0] n_cycles);
        repeat(n_cycles) @(posedge top_vif.clk);
    endtask: wait_cycles

    virtual task wait_rst_n();
        wait(top_vif.rst == 1'b1);
    endtask: wait_rst_n
'''

def get_base_sequence_template():
    return '''`ifndef __{name_upper}_SEQ_SV_
`define __{name_upper}_SEQ_SV_

import global_pkg::*;{bseq_reg_import}

class {name}_seq extends uvm_sequence;

    {env_name}_env {env_name}_env_h;
    // Virtual interface declarations
{vif_declarations}

    // Other virtual interface declarations

    // Config declarations
{cfg_declarations}

    // RAL_model-relative declarations
    {bseq_ral_decl}
    uvm_status_e status;
    rand uvm_reg_data_t data;

    // Other declarations
    uvm_table_printer _printer;


    `uvm_object_utils({name}_seq)

   //////////////////////////////////////////////////////////////
   // Used To "New" The Class
   //////////////////////////////////////////////////////////////
    function new(string name="{name}_seq");
        super.new(name);
        _printer = new();

    endfunction : new

    virtual task pre_body();
        super.pre_body();
        `uvm_info(get_type_name(), "Starting {name}_seq", UVM_MEDIUM)
        if (!uvm_config_db #({env_name}_env)::get(m_sequencer, "", "{env_name}_env", {env_name}_env_h))
            `uvm_error("{env_name_upper}_ENV:ERROR", "Env {env_name}_env is missing from config_db")
{vif_get}
        // Get other vitual interface


{cfg_get}
        // Get other cfg


        // Get reg-model handle
        {bseq_ral_assign}

    endtask

    virtual task body();
        //super.body();


    endtask

    virtual task post_body();
        //super.post_body();
        `uvm_info(get_type_name(), "{name}_seq end", UVM_MEDIUM)

    endtask

    //*************************************************
    //**  DEFINE YOUR GLOBAL TASKS AND FUNCTIONS   **
    //*************************************************

{top_if_tasks}



// inlcude each module comm task and functions
{inlcude_module_base_seq}

endclass: {name}_seq
`endif
'''

def get_block_base_sequence_template():
    return '''import uvm_pkg::*;
class {name}_block_base_seq extends uvm_sequence;

    // Virtual interface declarations
    virtual interface {name}_if {name}_vif;
    // Other virtual interface declarations

    // Config declarations
    {name}_pkg::{name}_base_cfg {name}_cfg_h;
`ifdef OPEN_EDA
    typedef {name}_pkg::{name}_base_cfg {name}_cfg_t;   // oEDA: no pkg-scoped type as a class-parameter argument
`endif

    {seq_ral_decl}

    // Other declarations
    uvm_table_printer _printer;


    `uvm_object_utils({name}_block_base_seq)

   //////////////////////////////////////////////////////////////
   // Used To "New" The Class
   //////////////////////////////////////////////////////////////
    function new(string name="{name}_block_base_seq");
        super.new(name);
        _printer = new();

    endfunction : new

    virtual task pre_body();
        super.pre_body();

        if (!uvm_config_db #(virtual interface {name}_if)::get(m_sequencer, "","{name}_vif", {name}_vif))
            `uvm_error("{name_upper}_VIF:ERROR", "VIF {name}_vif is missing from config_db")    
        // Get other vitual interface

`ifdef OPEN_EDA
        if (!uvm_config_db #({name}_cfg_t)::get(m_sequencer, "", "{name}_cfg", {name}_cfg_h))begin
`else
        if (!uvm_config_db #({name}_pkg::{name}_base_cfg)::get(m_sequencer, "", "{name}_cfg", {name}_cfg_h))begin
`endif
            `uvm_warning("{name_upper}_CFG:WARNING", "CFG {name}_cfg is missing from config_db,using default")
            {name}_cfg_h = new();
        end

        // Get other cfg

        {seq_ral_fetch}

    endtask

    virtual task body();
        // super.body();
        `uvm_info(get_type_name(), "Starting {name}_block_base_seq", UVM_MEDIUM)

    endtask

    virtual task post_body();
        // super.post_body();
        `uvm_info(get_type_name(), "{name}_block_base_seq end", UVM_MEDIUM)

    endtask

    //*************************************************
    //**  DEFINE YOUR {name_upper} COMMON TASKS AND FUNCTIONS   **
    //*************************************************


endclass: {name}_block_base_seq

/*  ====================================================================================  */
//  All {name} block sequence classes must inherit from the base class {name}_block_base_seq
/*  ====================================================================================  */

class {name}_smoke_block_seq extends {name}_block_base_seq;
    `uvm_object_utils({name}_smoke_block_seq)

    function new(string name="{name}_smoke_block_seq");
        super.new(name);
    endfunction : new

    task pre_body();
            super.pre_body();
    endtask

    task body();
        super.body(); 
        `uvm_info(get_type_name(), "{name}_smoke_block_seq start", UVM_MEDIUM);
    
        `uvm_info(get_type_name(), "{name}_smoke_block_seq end", UVM_MEDIUM);

    endtask

    task post_body();
        super.post_body();
    endtask

endclass


'''


def get_seq_lib_template():
    return '''/*  ============================================================  */
/*  **  manage all module sequence                              ***/
/*  ============================================================  */
`include "{seq_name}_seq.sv"
{inlude_seq_lib}
'''


def get_naming_template():
    return '''/*  ============================================================  */
/*  ============================================================  */
/*  **  develop your {name} sequence here                       ***/
/*  ============================================================  */
/*  ============================================================  */

class {name}_seq extends base_seq;

    `uvm_object_utils({name}_seq)

    //////////////////////////////////////////////////////////////
    // Used To "New" The Class
    //////////////////////////////////////////////////////////////
    function new(string name="{name}_seq");
        super.new(name);

    endfunction : new

    task pre_body();
        super.pre_body();
        `uvm_info(get_type_name(), "Starting {name}_seq ", UVM_MEDIUM);
    endtask

    task body();
        super.body();
        

    endtask

    task post_body();
        `uvm_info(get_type_name(), "Ending {name}_seq ", UVM_MEDIUM);
        super.post_body();
    endtask

endclass

'''


def get_module_seq_template():
    return '''/*  ============================================================  */
/*  ============================================================  */
/*  **  develop your {name} sequence here                       ***/
/*  ============================================================  */
/*  ============================================================  */

class {name}_base_seq extends base_seq;

    `uvm_object_utils({name}_base_seq)

    //////////////////////////////////////////////////////////////
    // Used To "New" The Class
    //////////////////////////////////////////////////////////////
    function new(string name="{name}_base_seq");
        super.new(name);

    endfunction : new

    task pre_body();
        super.pre_body();
        `uvm_info(get_type_name(), "Starting {name}_base_seq ", UVM_MEDIUM);
    endtask

    task body();
        super.body();
        // build your common cfg or init operation here

    endtask

    task post_body();
        `uvm_info(get_type_name(), "Ending {name}_base_seq ", UVM_MEDIUM);
        super.post_body();
    endtask

endclass


/*  ====================================================================================  */
//  All {name} sequence classes must inherit from the base class {name}_base_seq
/*  ====================================================================================  */

class {name}_smoke_seq extends {name}_base_seq;
    `uvm_object_utils({name}_smoke_seq)

    function new(string name="{name}_smoke_seq");
        super.new(name);
    endfunction : new

    task pre_body();
            super.pre_body();
    endtask

    task body();
        super.body(); 
        `uvm_info(get_type_name(), "{name}_smoke_seq start", UVM_MEDIUM);
    
        `uvm_info(get_type_name(), "{name}_smoke_seq end", UVM_MEDIUM);

    endtask

    task post_body();
        super.post_body();
    endtask

endclass

'''

def get_module_base_seq_template():
    return '''/*  ============================================================  */
/*  ============================================================  */
/*  **  Define your {name}-relative global common methods here ** */
/*  **  If not needed, the file can be removed                 ** */
/*  ============================================================  */
/*  ============================================================  */
'''


def get_module_test_template():
    return '''
class {name}_base_test extends base_test;

    string report_id = "{name}_base_test";
    // automation macro
    `uvm_component_utils_begin({name}_base_test)
    `uvm_component_utils_end

    // constructor
    function new(string name = "{name}_base_test",uvm_component parent);
        super.new(name,parent);
    endfunction : new

    virtual function void build_phase(uvm_phase phase);
    begin
        super.build_phase(phase);
    end
    endfunction: build_phase

    task main_phase(uvm_phase phase);
        super.main_phase(phase);
    endtask

endclass : {name}_base_test

class {name}_smoke_test extends {name}_base_test;

    string report_id = "{name}_smoke_test"; 
    // automation macro
    `uvm_component_utils_begin({name}_smoke_test)
    `uvm_component_utils_end

    // constructor
    function new(string name = "{name}_smoke_test",uvm_component parent);
        super.new(name,parent);
    endfunction : new

    virtual function void build_phase(uvm_phase phase);
        begin
            super.build_phase(phase);
        end
    endfunction: build_phase

    virtual function void start_of_simulation_phase(uvm_phase phase);
        super.start_of_simulation_phase(phase);
        //eg.        
        //set_if_checks_enable(.name("{name}_if"),.enable(OFF));
        //set_if_cov_enable(.name("{name}_if"),.enable(OFF));
        //set_mon_checks_enable(.name("{name}_monitor_h"),.enable(OFF));
        //set_mon_cov_enable(.name("{name}_monitor_h"),.enable(OFF));
        //set_sb_checks_enable(.name("{name}_scoreboard_h"),.enable(OFF));

    endfunction: start_of_simulation_phase

    task main_phase(uvm_phase phase);
 
        {name}_smoke_seq   seq;
        phase.raise_objection(this);
        seq = {name}_smoke_seq::type_id::create("{name}_smoke_seq");
        seq.start(vseqr_h.{name}_seqr_h);
        phase.drop_objection(this);

    endtask
    
endclass : {name}_smoke_test

'''


def get_base_test_template():
    return '''`ifndef __{name_upper}_TEST_SV_
`define __{name_upper}_TEST_SV_

import "DPI-C" function int wallclock();

class {name}_test extends uvm_test;

    int unsigned start_time_int;
    int unsigned end_time_int;
    string start_time_str;
    string end_time_str;

    {env_name}_env {env_name}_env_h;
    top_virtual_sequencer vseqr_h;
    
    // Virtual interface declarations
{vif_declarations}
    // Other virtual interface declarations



    // Config declarations
{cfg_declarations}

    // randomize declarations
{randomize_declaration}

    // cfg override declarations
{cfg_override_declarations}
    
    // global check setting function
    extern virtual function void set_enable_flag_debug();
    extern virtual function void set_enable(input string   array_name,input string   index_name,input on_off_t enable,input string event_bind="DEFAULT");
    extern virtual function void set_mon_checks_enable( input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_sb_checks_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_if_checks_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_mon_cov_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_if_cov_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");

    // ******************************************************************* 
    // *******User's Function and Task Declarations: *********************
    // *******************************************************************


    // automation macro
    `uvm_component_utils_begin({name}_test)
    `uvm_component_utils_end
    
    // constructor
    function new(string name = "{name}_test",uvm_component parent);
        super.new(name,parent);
    endfunction : new


    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);

        // Create the test environment
        `uvm_info(get_type_name(),"****** Creating {env_name}_env class ******",UVM_LOW);
        {env_name}_env_h = {env_name}_env::type_id::create("{env_name}_env_h", this);

        // Enable transaction recording for everything
        // Change your recording cfg depend on test scenario
        uvm_config_db#(int)::set(this, "*", "recording_detail" , UVM_FULL); //UVM_NONE,UVM_LOW,UVM_MEDIUM,UVM_FULL

        // Create all config objects
        `uvm_info(get_type_name(),"****** Creating All base_cfg class ******",UVM_LOW);   
{cfg_create}
        
        // Set all config objects
        `uvm_info(get_type_name(),"****** Setting All base_cfg class ******",UVM_LOW);
{cfg_set}

        // Set other objects
        uvm_config_db #({env_name}_env)::set(uvm_root::get(),"*", "{env_name}_env", {env_name}_env_h);
        uvm_config_db#(logic)::set(this, "*", "check_input_enable", 1);
        uvm_config_db#(logic)::set(this, "*", "check_pad_enable", 1);


        // Get all virtual interfaces
        `uvm_info(get_type_name(),"****** Getting All the virtual interface ******",UVM_LOW);
{vif_get}

        start_time_int = wallclock();
    endfunction : build_phase

    virtual function void connect_phase(uvm_phase phase);
        super.connect_phase(phase);

    endfunction : connect_phase

    virtual function void end_of_elaboration_phase(uvm_phase phase);
        super.end_of_elaboration_phase(phase);
        // Prints the topology.
        uvm_top.print_topology();
        vseqr_h = {env_name}_env_h.vseqr_h;

    endfunction: end_of_elaboration_phase

    virtual function void start_of_simulation_phase(uvm_phase phase);
        super.start_of_simulation_phase(phase);
        // randomize all module base cfg
{randomize_calls}

    endfunction: start_of_simulation_phase

    virtual task pre_reset_phase(uvm_phase phase);
        super.pre_reset_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_reset_phase phase", UVM_MEDIUM);
        //setting your prepare reset cfg here

    endtask : pre_reset_phase

    virtual task reset_phase(uvm_phase phase);
        super.reset_phase(phase);
        `uvm_info(get_type_name(), "Starting reset_phase phase", UVM_MEDIUM);
        //setting your rst operation here
        begin
            phase.raise_objection(this);
            //uvm_hdl_deposit("tb_top.RST",1);
            `uvm_info(get_type_name(),"tb reset triggered...",UVM_MEDIUM);
            phase.drop_objection(this);
        end
    endtask : reset_phase

    virtual task post_reset_phase(uvm_phase phase);
        super.post_reset_phase(phase);
        `uvm_info(get_type_name(), "Starting post_reset_phase phase", UVM_MEDIUM);
        //setting your post reset cfg here

    endtask : post_reset_phase

    virtual task pre_configure_phase(uvm_phase phase);
        super.pre_configure_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here

    endtask : pre_configure_phase

    virtual task configure_phase(uvm_phase phase); 
        super.configure_phase(phase);
        `uvm_info(get_type_name(), "Starting configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here
        begin
            //init_normal_seq init_seq;
            phase.raise_objection(this);
            //init_seq = init_normal_seq::type_id::create("init_seq");
            //init_seq.start(vseqr_h);
            phase.drop_objection(this);
        end
    
    endtask : configure_phase
    
    virtual task post_configure_phase(uvm_phase phase);
        super.post_configure_phase(phase);
        `uvm_info(get_type_name(), "Starting post_configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here
        begin
          phase.raise_objection(this);       
          //uvm_hdl_deposit("tb_top.RST",0);   //need to be updated
          `uvm_info(get_type_name(),"release tb reset...",UVM_MEDIUM);
          #1000ns;
          phase.drop_objection(this);
        end
    endtask : post_configure_phase


    virtual task pre_main_phase(uvm_phase phase);
        super.pre_main_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_main_phase phase", UVM_MEDIUM);
        //main operation
    endtask : pre_main_phase

    virtual task main_phase(uvm_phase phase);
        super.main_phase(phase);
        `uvm_info(get_type_name(), "Starting main_phase phase", UVM_MEDIUM);
        //main operation

    endtask : main_phase

    virtual task post_main_phase(uvm_phase phase);
        super.post_main_phase(phase);
        `uvm_info(get_type_name(), "Starting post_main_phase phase", UVM_MEDIUM);
        //main operation

    endtask : post_main_phase

    virtual task pre_shutdown_phase(uvm_phase phase);
        super.pre_shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : pre_shutdown_phase

    virtual task shutdown_phase(uvm_phase phase);
        super.shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : shutdown_phase

    virtual task post_shutdown_phase(uvm_phase phase);
        super.post_shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting post_shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : post_shutdown_phase

    virtual task run_phase(uvm_phase phase);
        super.run_phase(phase);
    	phase.raise_objection(this);

    	phase.drop_objection(this);
    endtask : run_phase



    virtual function void extract_phase( uvm_phase phase );
        super.extract_phase(phase);
        
    endfunction : extract_phase

    virtual function void check_phase( uvm_phase phase );
        super.check_phase(phase);
        
    endfunction : check_phase

    virtual function void report_phase( uvm_phase phase );
        super.report_phase(phase);
        end_time_int = wallclock();
        $display(">>>>>>>>>>>>>>>>>>>>>>>> %s Runned %d Hours<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<",get_type_name(), end_time_int-start_time_int);
    endfunction : report_phase

    virtual function void final_phase( uvm_phase phase );
        super.final_phase(phase);

    endfunction : final_phase

endclass : {name}_test


// Randomization functions
{randomize_functions}

// User's other randomization functions

// cfg override function
{cfg_override_functions}

// User's other cfg override function


// global check setting function

function void {name}_test::set_enable_flag_debug();
        string   name;   
        foreach(MON_CHECKS_ENABLE[name]) begin
            `uvm_info(report_id,$sformatf("MON_CHECKS_ENABLE[%s]=%b",name,MON_CHECKS_ENABLE[name]),UVM_LOW)
        end
        foreach(MON_COVERAGE_ENABLE[name]) begin
            `uvm_info(report_id,$sformatf("MON_COVERAGE_ENABLE[%s]=%b",name,MON_COVERAGE_ENABLE[name]),UVM_LOW)
        end
        foreach(SB_CHECKS_ENABLE[name]) begin
            `uvm_info(report_id,$sformatf("SB_CHECKS_ENABLE[%s]=%b",name,SB_CHECKS_ENABLE[name]),UVM_LOW)
        end
        foreach(IF_CHECKS_ENABLE[name]) begin
            `uvm_info(report_id,$sformatf("IF_CHECKS_ENABLE[%s]=%b",name,IF_CHECKS_ENABLE[name]),UVM_LOW)
        end
        foreach(IF_COVERAGE_ENABLE[name]) begin
            `uvm_info(report_id,$sformatf("IF_COVERAGE_ENABLE[%s]=%b",name,IF_COVERAGE_ENABLE[name]),UVM_LOW)
        end
endfunction


function void {name}_test::set_enable(input string   array_name,
                         input string   index_name,
                         input on_off_t enable,
                         input string event_bind="DEFAULT");

    string   name;   
    if(event_bind == "DEFAULT")begin
        case (array_name)
            "MON_CHECKS_ENABLE":
                if ( MON_CHECKS_ENABLE.exists(index_name) ) begin
                    MON_CHECKS_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting MON_CHECKS_ENABLE[%s] = %b\\n",
                                                    index_name, MON_CHECKS_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( MON_CHECKS_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    MON_CHECKS_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (MON_CHECKS_ENABLE.next(name));
                    end
                end // else: !if( MON_CHECKS_ENABLE.exists(index_name) )
            "SB_CHECKS_ENABLE":
                if ( SB_CHECKS_ENABLE.exists(index_name) ) begin
                    SB_CHECKS_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting SB_CHECKS_ENABLE[%s] = %b\\n",
                                                    index_name, SB_CHECKS_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( SB_CHECKS_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    SB_CHECKS_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (SB_CHECKS_ENABLE.next(name));
                    end
                end // else: !if( SB_CHECKS_ENABLE.exists(index_name) ) 
            "MON_COVERAGE_ENABLE":
                if ( MON_COVERAGE_ENABLE.exists(index_name) ) begin
                    MON_COVERAGE_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting MON_COVERAGE_ENABLE[%s] = %b\\n",
                                                    index_name, MON_COVERAGE_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( MON_COVERAGE_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    MON_COVERAGE_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (MON_COVERAGE_ENABLE.next(name));
                    end
                end // else: !if( MON_COVERAGE_ENABLE.exists(index_name) )
                
            "IF_CHECKS_ENABLE":
                if ( IF_CHECKS_ENABLE.exists(index_name) ) begin
                    IF_CHECKS_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting IF_CHECKS_ENABLE[%s] = %b\\n",
                                                    index_name, IF_CHECKS_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                        `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( IF_CHECKS_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    IF_CHECKS_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (IF_CHECKS_ENABLE.next(name));
                    end
                end // else: !if( IF_CHECKS_ENABLE.exists(index_name) )
                
            "IF_COVERAGE_ENABLE":
                if ( IF_COVERAGE_ENABLE.exists(index_name) ) begin
                    IF_COVERAGE_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting IF_COVERAGE_ENABLE[%s] = %b\\n",
                                                    index_name, IF_COVERAGE_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( IF_COVERAGE_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    IF_COVERAGE_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (IF_COVERAGE_ENABLE.next(name));
                    end
                end // else: !if( IF_COVERAGE_ENABLE.exists(index_name) )
            
        endcase // (array_name)
    
    end // if (event_bind == "DEFAULT")
endfunction: set_enable

function void {name}_test::set_mon_checks_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting mon check for %s",name),UVM_LOW)
        set_enable(.array_name("MON_CHECKS_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));
endfunction: set_mon_checks_enable    

function void {name}_test::set_sb_checks_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting sb check for %s",name),UVM_LOW)
        set_enable(.array_name("SB_CHECKS_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind) );

endfunction: set_sb_checks_enable

function void {name}_test::set_if_checks_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting if check for %s",name),UVM_LOW)
        set_enable(.array_name("IF_CHECKS_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));

endfunction: set_if_checks_enable

function void {name}_test::set_mon_cov_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting mon cov for %s",name),UVM_LOW)
        set_enable(.array_name("MON_COVERAGE_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));

endfunction: set_mon_cov_enable

function void {name}_test::set_if_cov_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting if cov for %s",name),UVM_LOW)
        set_enable(.array_name("IF_COVERAGE_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));

endfunction: set_if_cov_enable


// *************************************************************
// *******function and task defination: ************************
// *************************************************************

`endif //`ifndef __{name_upper}_TEST_SV_
'''

def get_top_ral_snippets(enable_ral, env_name='top', hdl_path_root='tb_top'):
    """Chip-level RAL wiring for the system flow (top_env / top_vseqr / base_seq / uvm.f).
    The system has ONE chip model built from the whole reg table CSV - per-module
    enable_ral has no system-level meaning; this flag is chip-global."""
    if enable_ral:
        return {
            "top_ral_decl":    "// register model object declaration" + chr(10) +
                               "    RAL_PKG::ral_gen_main " + chr(9) + "ral;",
            "top_ral_build":   "// Create RAL model and cfg db setting" + chr(10) +
                               '        ral  = RAL_PKG::ral_gen_main::type_id::create("ral", this);' + chr(10) +
                               '        ral.configure(null, "");' + chr(10) +
                               "        ral.build();" + chr(10) +
                               "        ral.set_coverage(UVM_CVR_ALL);" + chr(10) +
                               "        ral.lock_model();" + chr(10) +
                               "        ral.reset();" + chr(10) +
                               '        ral.set_hdl_path_root("%s"); // config ral_hdl_path_root: chip hierarchy for backdoor access' % hdl_path_root + chr(10) +
                               chr(10) +
                               '        uvm_config_db#(RAL_PKG::ral_gen_main)::set(uvm_root::get(), "*", "ral", ral);',
            "top_ral_connect": "vseqr_h.ral = this.ral;",
            # no leading indentation: the template placeholders carry it
            "vsqr_ral_decl":   "RAL_PKG::ral_gen_main " + chr(9) + "ral;",
            "bseq_ral_decl":   "RAL_PKG::ral_gen_main ral;",
            "bseq_ral_assign": "ral = " + env_name + "_env_h.ral;",
            "bseq_reg_import": chr(10) + "import reg_mdl_pkg::*;",
            "flist_ral":       "../../../verify/utils/reg/reg_mdl_pkg.sv" + chr(10) +
                               "../../../verify/ral/ral_reg_model.sv",
        }
    return {
        "top_ral_decl":    "// no chip RAL: enable_ral is false at config top level",
        "top_ral_build":   "// no chip RAL model created (enable_ral is false)",
        "top_ral_connect": "// no RAL: vseqr carries no model handle",
        "vsqr_ral_decl":   "// no chip RAL: enable_ral is false at config top level",
        "bseq_ral_decl":   "// no chip RAL: enable_ral is false at config top level",
        "bseq_ral_assign": "        // no RAL: no model handle",
        "bseq_reg_import": "",
        "flist_ral":       "",
    }


def get_top_frontdoor_snippets(config):
    """System-level RAL frontdoor: config top-level ral_frontdoor names the module whose UVC
    carries chip register access (its reg2<bus> adapter + sequencer drive the chip map).
    The chip has ONE default_map, which takes ONE bus sequencer - hence one module.
    Empty = not wired (backdoor / hdl_path access only). Rules: config_errors()."""
    fd = str(config.get('ral_frontdoor', '') or '').lower()
    mod = next((m for m in config.get('modules', []) if str(m.get('name', '')).lower() == fd), None)
    if fd and mod and config.get('enable_ral', True) and mod.get('adapter_type'):
        bus = mod['adapter_type']
        return {
            "top_fd_decl":    "    %s_pkg::%s_reg2%s_adapter   %s_adapter_h;   // RAL frontdoor (ral_frontdoor)" % (fd, fd, bus, fd),
            "top_fd_create":  '        %s_adapter_h = %s_pkg::%s_reg2%s_adapter::type_id::create("%s_adapter_h", this);'
                              % (fd, fd, fd, bus, fd),
            "top_fd_connect": "        ral.default_map.set_sequencer(%s_env_h.vseqr_h, %s_adapter_h);" % (fd, fd) + chr(10) +
                              "        ral.default_map.set_auto_predict(1);",
        }
    return {
        "top_fd_decl":    "",
        "top_fd_create":  "",
        "top_fd_connect": "        // not wired: config ral_frontdoor is empty - backdoor / hdl_path access only",
    }


def get_block_test_ral_snippets(enable_ral):
    """RAL wiring for the block base test/seq and the block uvm.f filelist.
    RAL_PKG (ral_reg_model.sv) and reg_mdl_pkg only exist when the RAL model is
    generated, so ral-disabled modules must not reference them."""
    if enable_ral:
        return {
            "ral_handle":    "RAL_PKG::ral_gen_main                       ral;",
            "ral_build":     "// Create RAL model and cfg db setting" + chr(10) +
                             '        ral  = RAL_PKG::ral_gen_main::type_id::create("ral", this);' + chr(10) +
                             '        ral.configure(null, "");' + chr(10) +
                             "        ral.build();" + chr(10) +
                             "        ral.set_coverage(UVM_CVR_ALL);" + chr(10) +
                             "        ral.lock_model();" + chr(10) +
                             "        ral.reset();" + chr(10) +
                             '        ral.set_hdl_path_root("tb_top"); //need to be updated' + chr(10) +
                             chr(10) +
                             '        uvm_config_db#(RAL_PKG::ral_gen_main)::set(uvm_root::get(), "*", "ral", ral);',
            "ral_predict":   "ral.default_map.set_auto_predict(1);",
            "seq_ral_decl":  "// RAL_model-relative declarations" + chr(10) +
                             "    RAL_PKG::ral_gen_main ral;" + chr(10) +
                             "    uvm_status_e status;" + chr(10) +
                             "    rand uvm_reg_data_t data;",
            "seq_ral_fetch": "// Get reg-model handle" + chr(10) +
                             '        if(!uvm_config_db#(RAL_PKG::ral_gen_main)::get(m_sequencer,"", "ral" ,ral))' + chr(10) +
                             '            `uvm_error(get_full_name(), "Ral handle missing")',
            "flist_ral":     "../../../verify/utils/reg/reg_mdl_pkg.sv" + chr(10) +
                             "../../../verify/ral/ral_reg_model.sv",
        }
    return {
        "ral_handle":    "// no RAL: enable_ral is false for this module",
        "ral_build":     "// no RAL model created (enable_ral is false)",
        "ral_predict":   "// no RAL: auto-predict not wired",
        "seq_ral_decl":  "// no RAL: register front-door/backdoor not used",
        "seq_ral_fetch": "",
        "flist_ral":     "",
    }


def get_block_test_adapter_snippets(name, bus_type, adapter_type):
    """Adapter wiring for <name>_block_base_test. The adapter class (and its pkg include) only
    exists when adapter_type is non-empty, so the test must not reference it otherwise."""
    if adapter_type:
        return {
            "adapter_decl":    f"{name}_pkg::{name}_reg2{bus_type}_adapter   {name}_adapter_h;",
            "adapter_create":  f"// create adapter\n        {name}_adapter_h = {name}_pkg::{name}_reg2{bus_type}_adapter::type_id::create(\"{name}_adapter_h\", this);",
            "adapter_connect": f"ral.default_map.set_sequencer({name}_env_h.vseqr_h, {name}_adapter_h);",
        }
    return {
        "adapter_decl":    "// no adapter: adapter_type is empty for this module",
        "adapter_create":  "// no adapter created (adapter_type is empty)",
        "adapter_connect": "// no adapter: RAL map has no bus sequencer, register front-door access is not wired",
    }


def get_block_base_test_template():
    return '''import "DPI-C" function int wallclock();
import global_pkg::*;
class {name}_block_base_test extends uvm_test;

    int unsigned start_time_int;
    int unsigned end_time_int;
    string start_time_str;
    string end_time_str;

    {name}_pkg::{name}_env                      {name}_env_h;
    {ral_handle}
    {adapter_decl}

    // Virtual interface declarations
    virtual interface {name}_if {name}_vif;
    // Other virtual interface declarations

    // Config declarations
    {name}_pkg::{name}_base_cfg {name}_cfg_h;
`ifdef OPEN_EDA
    typedef {name}_pkg::{name}_base_cfg {name}_cfg_t;   // oEDA: no pkg-scoped type as a class-parameter argument
`endif

    // randomize declarations
    extern virtual function void {name}_cfg_randomize();

    // cfg override declarations
    extern virtual function void set_{name}_cfg_type(input string {name}_cfg_override, bit replace=1);

    // global check setting function
    extern virtual function void set_enable(input string   array_name,input string   index_name,input on_off_t enable,input string event_bind="DEFAULT");
    extern virtual function void set_mon_checks_enable( input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_sb_checks_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_if_checks_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_mon_cov_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_if_cov_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    // ******************************************************************* 
    // *******User's Function and Task Declarations: *********************
    // *******************************************************************

    // automation macro
    `uvm_component_utils_begin({name}_block_base_test)
    `uvm_component_utils_end
    
    // constructor
    function new(string name = "{name}_block_base_test",uvm_component parent);
        super.new(name,parent);
    endfunction : new


    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);

        // Enable transaction recording for everything
        // Change your recording cfg depend on test scenario
        uvm_config_db#(int)::set(this, "*", "recording_detail" , UVM_FULL); //UVM_NONE,UVM_LOW,UVM_MEDIUM,UVM_FULL

        // Create the test environment
        `uvm_info(get_type_name(),"****** Creating {name}_env class ******",UVM_LOW);
        {name}_env_h = {name}_pkg::{name}_env::type_id::create("{name}_env_h", this);
        {name}_env_h.drv_is_active = UVM_ACTIVE;
        
        {adapter_create}

        // Create all config objects
        `uvm_info(get_type_name(),"****** Creating All base_cfg class ******",UVM_LOW);   
        {name}_cfg_h = {name}_pkg::{name}_base_cfg::type_id::create("{name}_cfg_h", this);
        // Set all config objects
        `uvm_info(get_type_name(),"****** Setting All base_cfg class ******",UVM_LOW);
`ifdef OPEN_EDA
        uvm_config_db #({name}_cfg_t)::set(uvm_root::get(),"*", "{name}_cfg", {name}_cfg_h);
`else
        uvm_config_db #({name}_pkg::{name}_base_cfg)::set(uvm_root::get(),"*", "{name}_cfg", {name}_cfg_h);
`endif

        // Set other objects

        // Get all virtual interfaces
        `uvm_info(get_type_name(),"****** Getting All the virtual interface ******",UVM_LOW);
        if (!uvm_config_db #(virtual interface {name}_if)::get(this, "", "{name}_vif", {name}_vif))
            `uvm_error("{name_upper}_VIF:ERROR", "VIF {name}_vif is missing from config_db")

        start_time_int = wallclock();

        {ral_build}


    endfunction : build_phase

    virtual function void connect_phase(uvm_phase phase);
        super.connect_phase(phase);
        //set regmodel prediction
        {adapter_connect}
        {ral_predict}

    endfunction : connect_phase

    virtual function void end_of_elaboration_phase(uvm_phase phase);
        super.end_of_elaboration_phase(phase);
        // Prints the topology.
        uvm_top.print_topology();
    endfunction: end_of_elaboration_phase

    virtual function void start_of_simulation_phase(uvm_phase phase);
        super.start_of_simulation_phase(phase);
        // randomize all module base cfg
        {name}_cfg_randomize();
    endfunction: start_of_simulation_phase

    virtual task pre_reset_phase(uvm_phase phase);
        super.pre_reset_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_reset_phase phase", UVM_MEDIUM);
        //setting your prepare reset cfg here

    endtask : pre_reset_phase

    virtual task reset_phase(uvm_phase phase);
        super.reset_phase(phase);
        `uvm_info(get_type_name(), "Starting reset_phase phase", UVM_MEDIUM);
        //setting your rst operation here
        begin
            phase.raise_objection(this);
            //uvm_hdl_deposit("tb_top.RST",1);
            `uvm_info(get_type_name(),"tb reset triggered...",UVM_MEDIUM);
            phase.drop_objection(this);
        end
    endtask : reset_phase

    virtual task post_reset_phase(uvm_phase phase);
        super.post_reset_phase(phase);
        `uvm_info(get_type_name(), "Starting post_reset_phase phase", UVM_MEDIUM);
        //setting your post reset cfg here

    endtask : post_reset_phase

    virtual task pre_configure_phase(uvm_phase phase);
        super.pre_configure_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here

    endtask : pre_configure_phase

    virtual task configure_phase(uvm_phase phase); 
        super.configure_phase(phase);
        `uvm_info(get_type_name(), "Starting configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here
        begin
            //init_normal_seq init_seq;
            phase.raise_objection(this);
            //init_seq = init_normal_seq::type_id::create("init_seq");
            //init_seq.start({name}_env_h.vseqr_h);
            phase.drop_objection(this);
        end
    
    endtask : configure_phase
    
    virtual task post_configure_phase(uvm_phase phase);
        super.post_configure_phase(phase);
        `uvm_info(get_type_name(), "Starting post_configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here
        begin
          phase.raise_objection(this);       
          //uvm_hdl_deposit("tb_top.RST",0);   //need to be updated
          `uvm_info(get_type_name(),"release tb reset...",UVM_MEDIUM);
          #1000ns;
          phase.drop_objection(this);
        end
    endtask : post_configure_phase


    virtual task pre_main_phase(uvm_phase phase);
        super.pre_main_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_main_phase phase", UVM_MEDIUM);
        //main operation
    endtask : pre_main_phase

    virtual task main_phase(uvm_phase phase);
        super.main_phase(phase);
        `uvm_info(get_type_name(), "Starting main_phase phase", UVM_MEDIUM);
        //main operation

    endtask : main_phase

    virtual task post_main_phase(uvm_phase phase);
        super.post_main_phase(phase);
        `uvm_info(get_type_name(), "Starting post_main_phase phase", UVM_MEDIUM);
        //main operation

    endtask : post_main_phase

    virtual task pre_shutdown_phase(uvm_phase phase);
        super.pre_shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : pre_shutdown_phase

    virtual task shutdown_phase(uvm_phase phase);
        super.shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : shutdown_phase

    virtual task post_shutdown_phase(uvm_phase phase);
        super.post_shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting post_shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : post_shutdown_phase

    virtual task run_phase(uvm_phase phase);
        super.run_phase(phase);
    	phase.raise_objection(this);

    	phase.drop_objection(this);
    endtask : run_phase



    virtual function void extract_phase( uvm_phase phase );
        super.extract_phase(phase);
        
    endfunction : extract_phase

    virtual function void check_phase( uvm_phase phase );
        super.check_phase(phase);
        
    endfunction : check_phase

    virtual function void report_phase( uvm_phase phase );
        super.report_phase(phase);
        end_time_int = wallclock();
        $display(">>>>>>>>>>>>>>>>>>>>>>>> %s Runned %d Hours<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<",get_type_name(), end_time_int-start_time_int);
    endfunction : report_phase

    virtual function void final_phase( uvm_phase phase );
        super.final_phase(phase);

    endfunction : final_phase

endclass : {name}_block_base_test


// Randomization functions

function void {name}_block_base_test::{name}_cfg_randomize();
    if({name}_cfg_h.randomize())
        `uvm_info(get_type_name(),{name}_cfg_h.sprint(),UVM_MEDIUM)
    else
        `uvm_fatal(get_type_name(),"{name}_cfg_h randomization failed")
endfunction

// User's other randomization functions

// cfg override function

function void {name}_block_base_test::set_{name}_cfg_type(input string {name}_cfg_override, bit replace=1);
    set_type_override("{name}_base_cfg", {name}_cfg_override, replace);
endfunction

// User's other cfg override function


// global check setting function
function void {name}_block_base_test::set_enable(input string   array_name,
                         input string   index_name,
                         input on_off_t enable,
                         input string event_bind="DEFAULT");

    string   name;   
    if(event_bind == "DEFAULT")begin
        case (array_name)
            "MON_CHECKS_ENABLE":
                if ( MON_CHECKS_ENABLE.exists(index_name) ) begin
                    MON_CHECKS_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting MON_CHECKS_ENABLE[%s] = %b\\n",
                                                    index_name, MON_CHECKS_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( MON_CHECKS_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    MON_CHECKS_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (MON_CHECKS_ENABLE.next(name));
                    end
                end // else: !if( MON_CHECKS_ENABLE.exists(index_name) )
            "SB_CHECKS_ENABLE":
                if ( SB_CHECKS_ENABLE.exists(index_name) ) begin
                    SB_CHECKS_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting SB_CHECKS_ENABLE[%s] = %b\\n",
                                                    index_name, SB_CHECKS_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( SB_CHECKS_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    SB_CHECKS_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (SB_CHECKS_ENABLE.next(name));
                    end
                end // else: !if( SB_CHECKS_ENABLE.exists(index_name) ) 
            "MON_COVERAGE_ENABLE":
                if ( MON_COVERAGE_ENABLE.exists(index_name) ) begin
                    MON_COVERAGE_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting MON_COVERAGE_ENABLE[%s] = %b\\n",
                                                    index_name, MON_COVERAGE_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( MON_COVERAGE_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    MON_COVERAGE_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (MON_COVERAGE_ENABLE.next(name));
                    end
                end // else: !if( MON_COVERAGE_ENABLE.exists(index_name) )
                
            "IF_CHECKS_ENABLE":
                if ( IF_CHECKS_ENABLE.exists(index_name) ) begin
                    IF_CHECKS_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting IF_CHECKS_ENABLE[%s] = %b\\n",
                                                    index_name, IF_CHECKS_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                        `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( IF_CHECKS_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    IF_CHECKS_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (IF_CHECKS_ENABLE.next(name));
                    end
                end // else: !if( IF_CHECKS_ENABLE.exists(index_name) )
                
            "IF_COVERAGE_ENABLE":
                if ( IF_COVERAGE_ENABLE.exists(index_name) ) begin
                    IF_COVERAGE_ENABLE[index_name] = (enable==ON);
                    `uvm_info(report_id,$sformatf("Setting IF_COVERAGE_ENABLE[%s] = %b\\n",
                                                    index_name, IF_COVERAGE_ENABLE[index_name]),UVM_MEDIUM)
                end else begin
                    //List valid names 
                    `uvm_info(report_id,"List of legal assoc array strings:",UVM_LOW);
                    if ( IF_COVERAGE_ENABLE.first(name) ) begin
                        do begin
                            `uvm_info(report_id,$sformatf("    IF_COVERAGE_ENABLE[%s]",name),UVM_LOW)
                        end
                        while (IF_COVERAGE_ENABLE.next(name));
                    end
                end // else: !if( IF_COVERAGE_ENABLE.exists(index_name) )
            
        endcase // (array_name)
    
    end // if (event_bind == "DEFAULT")
endfunction: set_enable

function void {name}_block_base_test::set_mon_checks_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting mon check for %s",name),UVM_LOW)
        set_enable(.array_name("MON_CHECKS_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));
endfunction: set_mon_checks_enable    

function void {name}_block_base_test::set_sb_checks_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting sb check for %s",name),UVM_LOW)
        set_enable(.array_name("SB_CHECKS_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind) );

endfunction: set_sb_checks_enable

function void {name}_block_base_test::set_if_checks_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting if check for %s",name),UVM_LOW)
        set_enable(.array_name("IF_CHECKS_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));

endfunction: set_if_checks_enable

function void {name}_block_base_test::set_mon_cov_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting mon cov for %s",name),UVM_LOW)
        set_enable(.array_name("MON_COVERAGE_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));

endfunction: set_mon_cov_enable

function void {name}_block_base_test::set_if_cov_enable(input string   name,input on_off_t enable,input string   event_bind="DEFAULT");

        `uvm_info(get_full_name(),$psprintf("setting if cov for %s",name),UVM_LOW)
        set_enable(.array_name("IF_COVERAGE_ENABLE"),.index_name(name),.enable(enable),.event_bind(event_bind));

endfunction: set_if_cov_enable


// *************************************************************
// *******function and task defination: ************************
// *************************************************************


/*  ====================================================================================  */
//  All {name} block test classes must inherit from the base class {name}_block_base_test
/*  ====================================================================================  */



class {name}_smoke_block_test extends {name}_block_base_test;

    string report_id = "{name}_smoke_block_test"; 
    // automation macro
    `uvm_component_utils_begin({name}_smoke_block_test)
    `uvm_component_utils_end

    // constructor
    function new(string name = "{name}_smoke_block_test",uvm_component parent);
        super.new(name,parent);
    endfunction : new

    virtual function void build_phase(uvm_phase phase);
        begin
            super.build_phase(phase);
        end
    endfunction: build_phase

    virtual function void start_of_simulation_phase(uvm_phase phase);
        super.start_of_simulation_phase(phase);
        //eg.
        //set_if_checks_enable(.name("{name}_if"),.enable(OFF));
        //set_if_cov_enable(.name("{name}_if"),.enable(OFF));
        //set_mon_checks_enable(.name("{name}_monitor_h"),.enable(OFF));
        //set_mon_cov_enable(.name("{name}_monitor_h"),.enable(OFF));
        //set_sb_checks_enable(.name("{name}_scoreboard_h"),.enable(OFF));

    endfunction: start_of_simulation_phase

    task main_phase(uvm_phase phase);
 
        {name}_smoke_block_seq   seq;
        phase.raise_objection(this);
        seq = {name}_smoke_block_seq::type_id::create("{name}_smoke_block_seq");
        seq.start({name}_env_h.vseqr_h);
        phase.drop_objection(this);

    endtask
    
endclass : {name}_smoke_block_test



'''

def get_subsys_base_seq_template():
    """<ss>_subsys_base_seq.sv - the N-member counterpart of the block base seq:
    per-member vif/cfg fetch, no env fetch, chip RAL handle when the subsystem
    uses RAL (top enable_ral AND at least one member enable_ral)."""
    return '''import uvm_pkg::*;
import global_pkg::*;
class {ss}_subsys_base_seq extends uvm_sequence;

    // Virtual interface declarations
{vif_declarations}
    // Other virtual interface declarations

    // Config declarations
{cfg_declarations}
    // Other declarations
    uvm_table_printer _printer;

    {seq_ral_decl}


    `uvm_object_utils({ss}_subsys_base_seq)

   //////////////////////////////////////////////////////////////
   // Used To "New" The Class
   //////////////////////////////////////////////////////////////
    function new(string name="{ss}_subsys_base_seq");
        super.new(name);
        _printer = new();

    endfunction : new

    virtual task pre_body();
        super.pre_body();

{vif_get}
        // Get other vitual interface

{cfg_get}
        // Get other cfg

        {seq_ral_fetch}

    endtask

    virtual task body();
        // super.body();
        `uvm_info(get_type_name(), "Starting {ss}_subsys_base_seq", UVM_MEDIUM)

    endtask

    virtual task post_body();
        // super.post_body();
        `uvm_info(get_type_name(), "{ss}_subsys_base_seq end", UVM_MEDIUM)

    endtask

    //*************************************************
    //**  DEFINE YOUR {ss_upper} COMMON TASKS AND FUNCTIONS   **
    //*************************************************


endclass: {ss}_subsys_base_seq

/*  ====================================================================================  */
//  All {ss} subsystem sequence classes must inherit from the base class {ss}_subsys_base_seq
/*  ====================================================================================  */

class {ss}_smoke_subsys_seq extends {ss}_subsys_base_seq;
    `uvm_object_utils({ss}_smoke_subsys_seq)

    function new(string name="{ss}_smoke_subsys_seq");
        super.new(name);
    endfunction : new

    task pre_body();
            super.pre_body();
    endtask

    task body();
        super.body();
        `uvm_info(get_type_name(), "{ss}_smoke_subsys_seq start", UVM_MEDIUM);

        `uvm_info(get_type_name(), "{ss}_smoke_subsys_seq end", UVM_MEDIUM);

    endtask

    task post_body();
        super.post_body();
    endtask

endclass


'''


def get_subsys_base_test_template():
    """<ss>_subsys_base_test.sv - the N-member counterpart of get_block_base_test_template():
    creates the member <mod>_envs directly (no top_env at subsystem level), sets
    drv_is_active per the subsystem drive map (drive members = UVM_ACTIVE, the others stay
    monitor-only) and wires the member adapters onto the ONE chip RAL model. The
    member-agnostic check-setting functions are reused verbatim from the block template
    (only the class prefix differs), so the toggle behaviour cannot drift between the two."""
    blk = get_block_base_test_template()
    _pre, _smoke = blk.split("//  All {name} block test classes must inherit from the base class {name}_block_base_test", 1)
    # slice the member-agnostic check-setting IMPLEMENTATIONS (set_enable + the five
    # set_*_enable wrappers). Anchor on the implementation signature, not the comment
    # (the comment also appears in the class body's extern-declaration section).
    _head, set_fns = _pre.split("function void {name}_block_base_test::set_enable(input string   array_name,", 1)
    set_fns = ("function void {ss}_subsys_base_test::set_enable(input string   array_name," + set_fns)
    set_fns = set_fns.replace("{name}_block_base_test", "{ss}_subsys_base_test").rstrip()
    return '''import "DPI-C" function int wallclock();
import global_pkg::*;
class {ss}_subsys_base_test extends uvm_test;

    int unsigned start_time_int;
    int unsigned end_time_int;
    string start_time_str;
    string end_time_str;

    // member environments (created directly - no top_env at subsystem level)
{env_declarations}
    {ral_handle}
{adapter_decls}

    // Virtual interface declarations
{vif_declarations}
    // Other virtual interface declarations

    // Config declarations
{cfg_declarations}

    // randomize declarations
{randomize_declarations}

    // cfg override declarations
{cfg_override_declarations}

    // global check setting function
    extern virtual function void set_enable(input string   array_name,input string   index_name,input on_off_t enable,input string event_bind="DEFAULT");
    extern virtual function void set_mon_checks_enable( input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_sb_checks_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_if_checks_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_mon_cov_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    extern virtual function void set_if_cov_enable(input string   name, input on_off_t enable,input string   event_bind="DEFAULT");
    // *******************************************************************
    // *******User's Function and Task Declarations: *********************
    // *******************************************************************

    // automation macro
    `uvm_component_utils_begin({ss}_subsys_base_test)
    `uvm_component_utils_end

    // constructor
    function new(string name = "{ss}_subsys_base_test",uvm_component parent);
        super.new(name,parent);
    endfunction : new


    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);

        // Enable transaction recording for everything
        // Change your recording cfg depend on test scenario
        uvm_config_db#(int)::set(this, "*", "recording_detail" , UVM_FULL); //UVM_NONE,UVM_LOW,UVM_MEDIUM,UVM_FULL

        // Create the member test environments: drive members get UVM_ACTIVE (their UVC
        // drives the subsystem boundary), the others stay monitor-only (passive) - they
        // are driven through the subsystem-internal interconnect, a second driver on
        // their interface would conflict
        `uvm_info(get_type_name(),"****** Creating member env classes ******",UVM_LOW);
{env_creates}

        // Create all member config objects
{cfg_creates}

{adapter_creates}

        // Get all virtual interfaces
        `uvm_info(get_type_name(),"****** Getting All the virtual interface ******",UVM_LOW);
{vif_gets}

        start_time_int = wallclock();

        {ral_build}


    endfunction : build_phase

    virtual function void connect_phase(uvm_phase phase);
        super.connect_phase(phase);
        //set regmodel prediction
{adapter_connects}
        {ral_predict}

    endfunction : connect_phase

    virtual function void end_of_elaboration_phase(uvm_phase phase);
        super.end_of_elaboration_phase(phase);
        // Prints the topology.
        uvm_top.print_topology();
    endfunction: end_of_elaboration_phase

    virtual function void start_of_simulation_phase(uvm_phase phase);
        super.start_of_simulation_phase(phase);
        // randomize all member base cfg
{randomize_calls}
    endfunction: start_of_simulation_phase

    virtual task pre_reset_phase(uvm_phase phase);
        super.pre_reset_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_reset_phase phase", UVM_MEDIUM);
        //setting your prepare reset cfg here

    endtask : pre_reset_phase

    virtual task reset_phase(uvm_phase phase);
        super.reset_phase(phase);
        `uvm_info(get_type_name(), "Starting reset_phase phase", UVM_MEDIUM);
        //setting your rst operation here
        begin
            phase.raise_objection(this);
            //uvm_hdl_deposit("tb_top.RST",1);
            `uvm_info(get_type_name(),"tb reset triggered...",UVM_MEDIUM);
            phase.drop_objection(this);
        end
    endtask : reset_phase

    virtual task post_reset_phase(uvm_phase phase);
        super.post_reset_phase(phase);
        `uvm_info(get_type_name(), "Starting post_reset_phase phase", UVM_MEDIUM);
        //setting your post reset cfg here

    endtask : post_reset_phase

    virtual task pre_configure_phase(uvm_phase phase);
        super.pre_configure_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here

    endtask : pre_configure_phase

    virtual task configure_phase(uvm_phase phase);
        super.configure_phase(phase);
        `uvm_info(get_type_name(), "Starting configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here
        begin
            //init_normal_seq init_seq;
            phase.raise_objection(this);
            //init_seq = init_normal_seq::type_id::create("init_seq");
            //init_seq.start(<member>_env_h.vseqr_h);
            phase.drop_objection(this);
        end

    endtask : configure_phase

    virtual task post_configure_phase(uvm_phase phase);
        super.post_configure_phase(phase);
        `uvm_info(get_type_name(), "Starting post_configure_phase phase", UVM_MEDIUM);
        //setting your reg init cfg and warming up cfg here
        begin
          phase.raise_objection(this);
          //uvm_hdl_deposit("tb_top.RST",0);   //need to be updated
          `uvm_info(get_type_name(),"release tb reset...",UVM_MEDIUM);
          #1000ns;
          phase.drop_objection(this);
        end
    endtask : post_configure_phase


    virtual task pre_main_phase(uvm_phase phase);
        super.pre_main_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_main_phase phase", UVM_MEDIUM);
        //main operation
    endtask : pre_main_phase

    virtual task main_phase(uvm_phase phase);
        super.main_phase(phase);
        `uvm_info(get_type_name(), "Starting main_phase phase", UVM_MEDIUM);
        //main operation

    endtask : main_phase

    virtual task post_main_phase(uvm_phase phase);
        super.post_main_phase(phase);
        `uvm_info(get_type_name(), "Starting post_main_phase phase", UVM_MEDIUM);
        //main operation

    endtask : post_main_phase

    virtual task pre_shutdown_phase(uvm_phase phase);
        super.pre_shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting pre_shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : pre_shutdown_phase

    virtual task shutdown_phase(uvm_phase phase);
        super.shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : shutdown_phase

    virtual task post_shutdown_phase(uvm_phase phase);
        super.post_shutdown_phase(phase);
        `uvm_info(get_type_name(), "Starting post_shutdown_phase phase", UVM_MEDIUM);
        // setting power off cfg here

    endtask : post_shutdown_phase

    virtual task run_phase(uvm_phase phase);
        super.run_phase(phase);
    	phase.raise_objection(this);

    	phase.drop_objection(this);
    endtask : run_phase



    virtual function void extract_phase( uvm_phase phase );
        super.extract_phase(phase);

    endfunction : extract_phase

    virtual function void check_phase( uvm_phase phase );
        super.check_phase(phase);

    endfunction : check_phase

    virtual function void report_phase( uvm_phase phase );
        super.report_phase(phase);
        end_time_int = wallclock();
        $display(">>>>>>>>>>>>>>>>>>>>>>>> %s Runned %d Hours<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<",get_type_name(), end_time_int-start_time_int);
    endfunction : report_phase

    virtual function void final_phase( uvm_phase phase );
        super.final_phase(phase);

    endfunction : final_phase

endclass : {ss}_subsys_base_test


// Randomization functions

{randomize_functions}

// cfg override function

{cfg_override_functions}

// global check setting function
''' + set_fns + '''

/*  ====================================================================================  */
//  All {ss} subsystem test classes must inherit from the base class {ss}_subsys_base_test
/*  ====================================================================================  */



class {ss}_smoke_subsys_test extends {ss}_subsys_base_test;

    string report_id = "{ss}_smoke_subsys_test";
    // automation macro
    `uvm_component_utils_begin({ss}_smoke_subsys_test)
    `uvm_component_utils_end

    // constructor
    function new(string name = "{ss}_smoke_subsys_test",uvm_component parent);
        super.new(name,parent);
    endfunction : new

    virtual function void build_phase(uvm_phase phase);
        begin
            super.build_phase(phase);
        end
    endfunction: build_phase

    virtual function void start_of_simulation_phase(uvm_phase phase);
        super.start_of_simulation_phase(phase);
        //eg.
        //set_if_checks_enable(.name("<member>_if"),.enable(OFF));
        //set_if_cov_enable(.name("<member>_if"),.enable(OFF));
        //set_mon_checks_enable(.name("<member>_monitor_h"),.enable(OFF));
        //set_mon_cov_enable(.name("<member>_monitor_h"),.enable(OFF));
        //set_sb_checks_enable(.name("<member>_scoreboard_h"),.enable(OFF));

    endfunction: start_of_simulation_phase

    task main_phase(uvm_phase phase);

        {ss}_smoke_subsys_seq   seq;
        phase.raise_objection(this);
        seq = {ss}_smoke_subsys_seq::type_id::create("{ss}_smoke_subsys_seq");
        seq.start({smoke_seqr});
        phase.drop_objection(this);

    endtask

endclass : {ss}_smoke_subsys_test



'''


def get_tb_top_subsys_template():
    """tb_top_<ss>.sv skeleton - the N-member counterpart of get_tb_top_blk(): one
    interface instance + vif/config_db publication per member (ONE initial block,
    oEDA ordering rule), shared tb_clk, per-member if_conn include, DUT instance
    is hand work like on the block and system levels."""
    return '''//==============================================
//=====subsystem-level Tb for {ss}  ============
//==============================================

`timescale 1ns/1ps
module tb_top();
    import uvm_pkg::*;
    `include "uvm_macros.svh"

    // import tb-relative pkg


    // import dut-relative pkg


    // include tb-relative file
    `include "dump_wave.sv"

    // Interface instance and initialization: the vif assignment and the config_db
    // publication share ONE initial block (no ordering guarantee between initial blocks)
{if_instances}
{vif_declares}
    initial begin
{vif_inits}
{vif_sets}
    end

    // Setting time display format
    initial begin
        $timeformat(-9, 3, "ns", 10);
    end

    // Clock and reset: reset asserted from time 0 and held for 20 clocks (placeholder:
    // the subsystem's real clock/reset scheme is hand work, like the DUT instance)
    logic tb_clk;
    initial begin
        tb_clk = 1'b0;
        forever #5 tb_clk = ~tb_clk;
    end
{clk_assigns}
    initial begin
{rst_sets}
        repeat (20) @(posedge tb_clk);
{rst_clears}
    end

    // DUT <-> interface signal connection (intf/, RTL or gate/post-layout variant),
    // one include per member: declares the dut_* nets the DUT instance below binds to
    // - keep it BEFORE the DUT
{if_conn_includes}

    // DUT instance (hand work): instantiate the SUBSYSTEM DUT and wire its boundary
    // ports to the dut_* nets of the member if_conn files, e.g.
    //   <ss_dut> u_<ss_dut> (.CLK(dut_clk), .RST_N(dut_rst_n), ...);
    // Gray-box taps (if_conn Part 2) refer to tb_top.<path inside the subsystem DUT>.


    // Setting UPF initial config


    `ifndef OPEN_EDA
        // Program  < sdf_annotate >  instantiation
        sdf_annotate sdf_annotate();
    `endif

    initial begin run_test(""); end

endmodule

`ifndef OPEN_EDA
//***************************************************************************
//******* Program  < sdf_annotate >  is used for annotate sdf file.  ********
//***************************************************************************
program sdf_annotate;
    `include "tb_sdf.sv"
endprogram
`endif

// Other Component Module


// include dut-relative file

'''


def get_subsys_uvm_f():
    """tb_top/filelist/uvm_subsys_<ss>.f - the subsystem counterpart of the block
    filelist: base pkgs, one member uvc script/uvm.f per member, the subsystem
    base seq/test pair and the subsystem tb top source list."""
    return '''//----------------------------------------------------------------------------------------
// Place Subsystem Uvm-base Env Filelist Here
//----------------------------------------------------------------------------------------

// --------------BASE FILE Start--------------------
../../../verify/utils/global_pkg.sv
{flist_ral}

../../../verify/utils/base_uvc/base_uvc_pkg.sv

// --------------BASE FILE End----------------------


// --------------MEMBER UVC Start--------------------
{member_uvm_f}
// --------------MEMBER UVC End----------------------

../../../verify/seq/{ss}_subsys_base_seq.sv
../../../verify/test/{ss}_subsys_base_test.sv

-f ../../../verify/tb_top/filelist/tb_top_{ss}.f


'''


def get_subsys_mjson_template():
    """json/case/<ss>.json - the subsystem counterpart of the module case file:
    one inert smoke case carrying the +<SS>_SUBSYS_TEST macro (the token both flows
    derive the uvm_subsys_<ss>.f filelist from)."""
    return '''{{
    "name":"{ss}",
    "COMMON_VCS_MACRO_OPT":"",
    "tests":
    {{
    "{ss}_smoke_subsys_test":
        {{
            "stage1":"true",
			"stage2":"false",
			"smoke":"true",
			"full":"true",
			"codecoverage":"true",
			"iteration":"1",
			"UVM_TESTNAME":"{ss}_smoke_subsys_test",
			"VCS_MACRO_OPT":"+{ss_upper}_SUBSYS_TEST",
			"VCS_PLUSARGS_OPT":""
        }}
	}}
}}
'''


def get_top_env_template():
    return '''`ifndef __{env_name_upper}_ENV__SVH__
`define __{env_name_upper}_ENV__SVH__

class {env_name}_env extends uvm_env;

    `uvm_component_utils({env_name}_env)
    string      report_id = "{env_name}_env";

    {top_ral_decl}
    
    // top_virtual_sequencer declaration
    top_virtual_sequencer   vseqr_h;

    // module envs declarations
{env_declarations}

    // system-level checking and coverage: env/top_scoreboard.sv, env/top_coverage.sv
    // (filled by hand; each connects itself to the module monitors)
    top_scoreboard          top_scoreboard_h;
    top_coverage            top_coverage_h;

    // add reg-model-relative component declaration  
{top_fd_decl}



    // add VIP-relative component declaration  


    // new constructor
    function new(string name = "{env_name}_env" , uvm_component parent = null);
        super.new(name , parent);
    endfunction

    // build phase
    function void build_phase(uvm_phase phase);
        super.build_phase(phase);
        `ifdef UVM_ERR_QUIT_COUNT
            uvm_report_server::get_server().set_max_quit_count(`UVM_ERR_QUIT_COUNT);
        `endif
        // Create all module envs
{envs_create}
        
        // Setting the active driver
{env_drv_mode}

        // system-level scoreboard and coverage
        top_scoreboard_h = top_scoreboard::type_id::create("top_scoreboard_h", this);
        top_coverage_h   = top_coverage::type_id::create("top_coverage_h", this);

        // Create reg-model related component 
{top_fd_create}



        // Create VIP-relative component  
        

        // build the virtual sequencer
        vseqr_h = top_virtual_sequencer::type_id::create("vseqr_h", this); 

        {top_ral_build}

    endfunction


    function void connect_phase(uvm_phase phase);
        super.connect_phase(phase);

        {top_ral_connect}
        // connect virtual sequencer to subsequencers
{vsqr_connect}


        // cross-module connections live in top_scoreboard / top_coverage (their own connect_phase)


        // RAL frontdoor (config ral_frontdoor): the chip map's bus sequencer + adapter
{top_fd_connect}
        // connect reg-model-relative component    


        // connect VIP-relative component 



    endfunction

endclass
`endif // __{env_name_upper}_ENV__SVH__
'''

def get_top_pkg_template():
    
    return '''`ifndef __TOP_PKG__SV__
`define __TOP_PKG__SV__

`include "uvm_macros.svh"
`ifndef OPEN_EDA
`include "uvm_pkg.sv"
`endif

package top_pkg;
  import uvm_pkg::*;
  import global_pkg::*;
  //import reg_addr::*;         //USE YOUR REG DEFINE PKG IF YOU HAS ONE
  import base_uvc_pkg::*;

  //import all module pkg
{import_module_pkg}

  //add VIP-relative pkg begin


  //add VIP-relative pkg end

  `include "top_vseqr.sv"
  `include "top_scoreboard.sv"   // filled by hand
  `include "top_coverage.sv"     // filled by hand
  `include "{env_name}_env.sv"
  `include "{pid}_sequence_lib.sv"
  

  //include all module test
  `include "{test_name}_test.sv"
{include_mudule_test}

  //add VIP-relative test begin

  //add VIP-relative test end

  


endpackage: top_pkg
`endif //`ifndef __TOP_PKG__SV__
'''

def get_top_vsqr_template():
    
    return '''`ifndef __TOP_VIRTUAL_SEQUENCER__SVH__
`define __TOP_VIRTUAL_SEQUENCER__SVH__

class top_virtual_sequencer extends uvm_sequencer;

  //Control subsequences for convenient coordination and management

  // instance register model object
  {vsqr_ral_decl}
  // module squencer declaration
{seqr_declaration}
  
  //UVM automation macros for sequencers
  `uvm_component_utils_begin(top_virtual_sequencer)
{seqr_automation}
  `uvm_component_utils_end


  // constructor
  function new(string name = "top_virtual_sequencer", uvm_component parent = null);
    super.new(name, parent);
  endfunction : new

endclass
`endif // __TOP_VIRTUAL_SEQUENCER__SVH__
'''

def get_if_coon_template():
    return '''//The current file is used to connect DUT with testbeach under Gray-Box verify
//================================================================================================================
//======Strictly follow the signal classification among black-box signals ,gray-box signals, white-box signals====
//================================================================================================================


// Part 1
//================================================================================================================
//=========================================black-box signals begin================================================
// ******include Module input/output port signals in DUT *******
//================================================================================================================
// Black-box: one net per DUT port, named dut_<port>; the DUT instance in the tb top binds to them.
// The direction of each assign follows the port; adapt polarity or width here, not at the DUT.
//   wire [31:0] dut_addr;  assign dut_addr  = {module_name}_pif.addr;    // DUT input  <- interface
//   wire [31:0] dut_rdata; assign {module_name}_pif.rdata = dut_rdata;   // DUT output -> interface
//   wire        dut_rst_n; assign dut_rst_n = ~{module_name}_pif.rst;    // active-low reset
// The _gpls variant connects the netlist ports (e.g. bit-blasted buses) the same way.









//================================================================================================================
//=========================================black-box signals end==================================================
//================================================================================================================

// Part 2
//================================================================================================================
//=========================================gray-box signals begin=================================================
// ******include Key signal in DUT,Such as ctrl-reg,FSM-signal,flag bit*******
// ***   such signal for block-verify, asssertion check,or coverage sample ***
// ***   NOTE: coverage sample should skip GPLS 
//================================================================================================================
// Gray-box: hierarchical reads of key internals (RTL only - leave them out of the _gpls variant), e.g.
//   assign {module_name}_pif.fsm_state = u_<dut>.u_ctrl.state;









//================================================================================================================
//=========================================gray-box signals end===================================================
//================================================================================================================

// Part 3
//================================================================================================================
//=========================================white-box signals begin================================================
// ******include internal signal in DUT,Strongly related to design logic*******
// ***   submudule signals,gate-level signals,Fault-injection signals,debug signals...
// ***   NOTE: GPLS should consider the necessity of this signals
//================================================================================================================







//================================================================================================================
//=========================================white-box signals end==================================================
//================================================================================================================


'''


def get_tif_template():
    
    return '''interface {name}_if ();

  import uvm_pkg::*;
  import global_pkg::*;
  //import reg_addr::*;      //USE YOUR REG DEFINE PKG IF YOU HAS ONE
  string report_id = "{name}_if";
    
  logic checks_enable;      
  logic coverage_enable;    
  logic rst;
  logic clk;
  logic card_sel;
  logic[31:0] {name}_ctrl;

  initial begin
      IF_CHECKS_ENABLE["{name}_if"] = 1'b1;     //initially on
      IF_COVERAGE_ENABLE["{name}_if"] = 1'b1;   //initially on
      checks_enable   = 1'b1;                   //initially on
      coverage_enable = 1'b1;                   //initially on
  end

  //Real-time update of the flag signal in specific test scenarios
  always@(IF_CHECKS_ENABLE["{name}_if"]) checks_enable = IF_CHECKS_ENABLE["{name}_if"];
  always@(IF_COVERAGE_ENABLE["{name}_if"]) coverage_enable = IF_COVERAGE_ENABLE["{name}_if"];
  // project signals, assertions and coverage of this interface: {name}_if_pc.sv
  // (filled by hand)
 `include "{name}_if_pc.sv"
endinterface : {name}_if
'''

def get_testjson_template():
    return '''{{
	"UVM_VCS_MACRO_OPT": "+UVM_NO_DEPRECATED",
	"GLOBAL_VCS_MACOR_OPT": "+USE_RAL_MODEL+SIM_RAMDOM+UVM_ERR_QUIT_COUNT=100",
	"REAL_CORE_OPT":"",
	"modules":
    {{  
{modulelst}
	}}
}}
'''

def get_mjson_template(has_block=False):
    """json/case/<mod>.json. Only cases whose test class is
    generated: the system smoke case stays out of the regression groups until the system
    bring-up wires the chip DUT (arch section 1); the block smoke case exists only for
    has_tb_top modules. Macro/plusarg fields carry only the level token."""
    block = ''',
    "{module_name}_smoke_block_test":
        {{
            "stage1":"true",
			"stage2":"false",
			"smoke":"true",
			"full":"true",
			"codecoverage":"true",
			"iteration":"1",
			"UVM_TESTNAME":"{module_name}_smoke_block_test",
			"VCS_MACRO_OPT":"+{module_name_upper}_BLOCK_TEST",
			"VCS_PLUSARGS_OPT":""
        }}''' if has_block else ""
    return '''{{
    "name":"{module_name}",
    "COMMON_VCS_MACRO_OPT":"",
    "tests":
    {{
    "{module_name}_smoke_test":
        {{
            "stage1":"false",
			"stage2":"false",
			"smoke":"false",
			"full":"false",
			"codecoverage":"true",
			"iteration":"1",
			"UVM_TESTNAME":"{module_name}_smoke_test",
			"VCS_MACRO_OPT":"",
			"VCS_PLUSARGS_OPT":""
        }}''' + block + '''
	}}
}}
'''

def get_vif_declare():
    return '''//========================================
//==   instance all module interface    ==
//==   vitual if declaration            ==
//========================================
{if_instance}
// Other Interface Instances

{vif_declare}
// Other Vitual Interface Declare 

// Vif assignment and config_db set run in one initial block: the handles must
// be assigned before they are published, independent of initial-block order.
initial begin
{vif_init}
	// Other Vitual Interface Initialization

	// TB Top set inteface
{vif_set}
    //Other Vitual Interface Setting

end

'''

def get_tb_top():
    return '''//==============================================
//=======System-level Tb for {pid}   ===========
//==============================================

`timescale 1ns/1ps
module tb_top();
    import uvm_pkg::*;
    `include "uvm_macros.svh"

    // import tb-relative pkg


    // import dut-relative pkg


    // include tb-relative file
    `include "vif_declare.sv"
    `include "dump_wave.sv" 



    // Setting time display format
    initial begin
        $timeformat(-9, 3, "ns", 10);
    end

    // Setting Rst initial config and signal connection




    // Setting Clkgen initial config and signal connection



    // DUT instance and signal connection (hand work): the DUT ports bind only to
    // dut_<port> nets; the nets and their connection to the UVC interfaces live in intf/<mod>_if_conn.sv / top_if_conn.sv
    // (included through if_conn.sv below)



    // Setting UPF initial config



    // Module < if_conn >  instantiation 
    if_conn if_conn();                                       


    `ifndef OPEN_EDA
    // Program  < sdf_annotate >  instantiation 
    sdf_annotate sdf_annotate();
    `endif
    // Setting Clkgen/Rst initial config (DUT integration plugs into tb_clk/tb_rst)
    logic tb_clk;
    logic tb_rst;
    initial begin
        tb_clk = 1'b0;
        forever #5 tb_clk = ~tb_clk;
    end
    initial begin
        tb_rst = 1'b1;
        repeat (20) @(posedge tb_clk);
        tb_rst = 1'b0;
    end
    initial begin run_test(""); end

endmodule


`include "if_conn.sv"

`ifndef OPEN_EDA
//***************************************************************************
//******* Program  < sdf_annotate >  is used for annotate sdf file.  ********
//***************************************************************************
program sdf_annotate;
    `include "tb_sdf.sv"
endprogram
`endif
// Other Component Module 


// include dut-relative file

'''

def get_tb_top_blk():
    return '''//==============================================
//=======block-level Tb for {pid}   ===========
//==============================================

`timescale 1ns/1ps
module tb_top();
    import uvm_pkg::*;
    `include "uvm_macros.svh"

    // import tb-relative pkg


    // import dut-relative pkg


    // include tb-relative file
    `include "dump_wave.sv"

    // Interface instance and initialization: the vif assignment and the config_db
    // publication share ONE initial block (no ordering guarantee between initial blocks)
    virtual  {pid}_if   {pid}_vif;
    {pid}_if            {pid}_pif();
    initial begin
        {pid}_vif = {pid}_pif;
        uvm_config_db#(virtual interface {pid}_if)::set(uvm_root::get(),"*","{pid}_vif", {pid}_vif);
    end

    // Setting time display format
    initial begin
        $timeformat(-9, 3, "ns", 10);
    end

    // Clock and reset: reset asserted from time 0 and held for 20 clocks
    logic tb_clk;
    initial begin
        tb_clk = 1'b0;
        forever #5 tb_clk = ~tb_clk;
    end
    assign {pid}_pif.clk = tb_clk;
    initial begin
        {pid}_pif.rst = 1'b1;
        repeat (20) @(posedge {pid}_pif.clk);
        {pid}_pif.rst = 1'b0;
    end

    // DUT <-> interface signal connection (intf/, RTL or gate/post-layout variant):
    // declares the dut_* nets the DUT instance below binds to - keep it BEFORE the DUT
    `ifndef GPL_SIM
        `include "{pid}_if_conn.sv"
    `else
        `include "{pid}_if_conn_gpls.sv"
    `endif

    // DUT instance (hand work): its ports bind only to the dut_* nets of the
    // if_conn file, never to interface signals directly, e.g.
    //   <dut> u_<dut> (.CLK(dut_clk), .RST_N(dut_rst_n), .ADDR(dut_addr), .RDATA(dut_rdata));


    // Setting UPF initial config


    `ifndef OPEN_EDA
        // Program  < sdf_annotate >  instantiation
        sdf_annotate sdf_annotate();
    `endif

    initial begin run_test(""); end

endmodule

`ifndef OPEN_EDA
//***************************************************************************
//******* Program  < sdf_annotate >  is used for annotate sdf file.  ********
//***************************************************************************
program sdf_annotate;
    `include "tb_sdf.sv"
endprogram
`endif

// Other Component Module


// include dut-relative file

'''


def get_if_conn():
    return '''//==============================================
//====== Manage each module's if_conn  =========
//==============================================

module if_conn;

    import uvm_pkg::*;

    //Other initial cfg


    `ifndef GPL_SIM

{include_if}

    `else

{include_if_gpls}


    `endif

    // Other if connection 

endmodule

'''

def get_dump():
    return '''//==============================================
//======     Setting dump waveform     =========
//==============================================

`ifdef OPEN_EDA
    initial begin
        $display("\\n[NOTE]\\tStart Dump FST waveform (Verilator) at%t\\n", $time);
        $dumpfile("wave.fst");
        $dumpvars(0, tb_top);
    end
`endif

`ifdef DUMP_VPD
    initial begin
        $display(\"\\n[NOTE]\\tStart Dump VPD at%t\\n\", $time);
        $vcdplusfile(\"novas.vpd\");
        $vcdpluson(12, `TB_TOP);
    end
`endif


`ifdef DUMP_FSDB
    initial begin
        $display(\"\\n[NOTE]\\tStart Dump FSDB at%t\\n\", $time);
        $fsdbDumpfile("novas.fsdb");
        $fsdbDumpMDA;
        
        `ifdef UPF
            $fsdbDumpvars(\"+power\");
        `endif

        $fsdbDumpvars(12,\"+all\",`TB_TOP);
        $fsdbDumpon;
    end
`endif

'''

def get_sdf():
    return '''//==============================================
//======  Rebuild sdf defination file ==========
//==============================================


`ifdef GPL_SIM

    // INSTACE 1
    //define instance path

    //define sdf path

    //sdf_annotate


    // INSTACE 2
    //define instance path

    //define sdf path

    //sdf_annotate
   
`endif

'''

def get_tb_define():
    return '''//----------------------------------------------------------------------------------------
// Define Tb-Relative Macro Here
// 1. define different Macro under BLOCK-LEVEL or SYSTEM-LEVEL 
// 2. define different Macro under RTL or GATE-NETLIST
//
// entry macro
//----------------------------------------------------------------------------------------
`define PROJ_ID                 dpu_w
`define TB_TOP                  tb_top

// ==========================================================================
// Define Paremater-type MACRO 
// ==========================================================================

//`define    PI  3


// ==========================================================================
// Define Path-type MACRO 
// ==========================================================================

//`define   UART   `TB_TOP.XX.XX




// ==========================================================================
// Define conditon-type MACRO 
// eg. behavior Simulation VS GPL_SIM , Sys-level VS sub-sys VS blcok
// ==========================================================================



// ==========================================================================
// Define Other MACRO 
// ==========================================================================


// include Other Macro Files 
// eg.
// `include "uvm_define.v"
// `include "vip_define.v"

'''


def get_rtl_define():
    return '''//----------------------------------------------------------------------------------------
// Place Your RTL-Relative Macro File Here
// Please Use file relative path.
//----------------------------------------------------------------------------------------

//eg. (paths relative to the compile dir, three levels below the repo root)
//../../../<design_root>/<macro_dir>/<defines>.sv

// RTL define files Start
// RTL define files End

'''


def get_top_f():
    return '''+incdir+../../../verify/tb_top/component
+incdir+../../../verify/tb_top/scripts
+incdir+../../../verify/tb_top/macro

//../../../verify/tb_top/component/TBD
../../../verify/tb_top/tb_top/tb_top_{pid}.sv

'''

def get_rtl_file_lst():
    return '''//----------------------------------------------------------------------------------------
// Place Your {kind} File Here
//----------------------------------------------------------------------------------------

// Custom-Design Lib File Start

// Custom-Design Lib File End


// Header FILE Start

// Header FILE End


// Module 1 Start

// Module 1 End

// Module 2 Start

// Module 2 END

// Module x...


'''

def get_lib_lst():
    return '''//----------------------------------------------------------------------------------------
// Place Your Foundry and Custom lib Here
//----------------------------------------------------------------------------------------

// --------------STANDARD LIB Start-------------------- 

// --------------STANDARD LIB End----------------------


// --------------Custom LIB Start----------------------

// --------------Custom LIB End------------------------


// --------------Modue x  Start------------------------

// --------------Modue x  End--------------------------
'''


def get_inclue_dir():
    return '''//----------------------------------------------------------------------------------------
// Place Your Include Dir Here
//----------------------------------------------------------------------------------------

// --------------DESIGN-RELATIVE Start-------------------- 
// eg. (paths relative to the compile dir, three levels below the repo root)
// +incdir+../../../<design_root>/<include_dir_1>/
// +incdir+../../../<design_root>/<include_dir_2>/

// --------------DESIGN-RELATIVE End----------------------


// --------------TB-RELATIVE Start----------------------

+incdir+../../../verify/ral
+incdir+../../../verify/env
+incdir+../../../verify/intf
+incdir+../../../verify/seq
+incdir+../../../verify/tb_top
+incdir+../../../verify/test
+incdir+../../../verify/utils/reg
+incdir+../../../verify/utils/base_uvc
+incdir+../../../verify/utils
+incdir+../../../verify/uvc

// --------------TB-RELATIVE End------------------------

'''

def get_glb_uvm_f():
    return '''//----------------------------------------------------------------------------------------
// Place Global Uvm-base Env Filelist Here
//----------------------------------------------------------------------------------------

// --------------BASE FILE Start-------------------- 
../../../verify/utils/global_pkg.sv
{flist_ral}

../../../verify/utils/base_uvc/base_uvc_pkg.sv

// --------------BASE FILE End----------------------


// --------------MODULE-FILE Start----------------------
{module_uvm_f}
// --------------MODULE-FIlE End------------------------



-f ../../../verify/tb_top/filelist/tb_top_{pid}.f
../../../verify/env/top_pkg.sv


'''

def get_blk_uvm_f():
    return '''//----------------------------------------------------------------------------------------
// Place Block Uvm-base Env Filelist Here
//----------------------------------------------------------------------------------------

// --------------BASE FILE Start-------------------- 
../../../verify/utils/global_pkg.sv
{flist_ral}

../../../verify/utils/base_uvc/base_uvc_pkg.sv

// --------------BASE FILE End----------------------


-f ../../../verify/uvc/{module_name}/script/uvm.f

../../../verify/seq/{module_name}_block_base_seq.sv
../../../verify/test/{module_name}_block_base_test.sv

-f ../../../verify/tb_top/filelist/tb_top_{module_name}.f


'''


def generate_tb_top(config, output_dir):
    """generate tb_top cfg tool..."""

    env_name = config['env_name'].lower()
    pid = config['project_name'].lower()
    test_name = config['test_name'].lower()
    modules = config.get('modules', [])
    

    tb_dir = os.path.join(output_dir, 'tb_top')
    os.makedirs(tb_dir, exist_ok=True)

    ## generate tb_top
    #
    tb_top_ls=[]
    adapter_ls=[]
    ral_map={}
    tb_top_ls.append(pid)
    for module in modules:
        has_tb_top = module['has_tb_top']
        adapter_type = module.get('adapter_type', '')
        module_name = module['name'].lower()
        if(has_tb_top):
            tb_top_ls.append(module_name)
        if(adapter_type):
            adapter_ls.append(module_name)
        ral_map[module_name] = module.get('enable_ral', True)


    ## generate components
    #  generate vitual if declare
    if_instance =[]
    vif_declare =[]
    vif_init    =[]
    vif_set     =[]
    #  generate if_conn
    include_if= []
    include_if_gpls= []
    #  generatedump_wave



    ## generate filelist
    #  generate  uvm_f
    module_uvm_f =[]
    ## generate data
    #  generate  


    if(config['has_top_if_cfg']):
        if_instance.append(f"top_if\ttop_pif();")
        vif_declare.append(f"virtual\ttop_if\ttop_vif;")
        vif_init.append(f"\ttop_vif = top_pif;")
        vif_set.append(f"\tuvm_config_db#(virtual interface top_if)::set(null,\"*\", \"top_vif\",top_vif);")

        include_if.append(f"\t\t`include \"top_if_conn.sv\"")
        include_if_gpls.append(f"\t\t`include \"top_if_conn_gpls.sv\"")
        module_uvm_f.append(f"../../../verify/env/top_if.sv")
    
    for module in modules:
        module_name = module['name'].lower()
        
        if_instance.append(f"{module_name}_if\t{module_name}_pif();")
        vif_declare.append(f"virtual\t{module_name}_if\t{module_name}_vif;")
        vif_init.append(f"\t{module_name}_vif = {module_name}_pif;")
        vif_set.append(f"\tuvm_config_db#(virtual interface {module_name}_if)::set(null,\"*\", \"{module_name}_vif\",{module_name}_vif);")

        include_if.append(f"\t\t`include \"{module_name}_if_conn.sv\"")
        include_if_gpls.append(f"\t\t`include \"{module_name}_if_conn_gpls.sv\"")
        module_uvm_f.append(f"-f ../../../verify/uvc/{module_name}/script/uvm.f")


    ## generate  component file 
    cmpt_dir = os.path.join(tb_dir, 'component')
    os.makedirs(cmpt_dir, exist_ok=True)

    vif_template = get_vif_declare()
    content = vif_template.format(if_instance='\n'.join(if_instance),
                                vif_declare='\n'.join(vif_declare),
                                vif_init='\n'.join(vif_init),
                                vif_set='\n'.join(vif_set)
                                )
                                  
    filepath = os.path.join(cmpt_dir, f'vif_declare.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")

    filepath = os.path.join(cmpt_dir, f'README')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("This folder stores object instance files and components that tb needs.")
    print(f"Generated: {filepath}")

    conn_template = get_if_conn()
    content = conn_template.format(include_if='\n'.join(include_if),include_if_gpls='\n'.join(include_if_gpls))
    filepath = os.path.join(cmpt_dir, f'if_conn.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")
    
    content = get_dump()
    filepath = os.path.join(cmpt_dir, f'dump_wave.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")

    content = get_sdf()
    filepath = os.path.join(cmpt_dir, f'tb_sdf.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")

    



    ## generate  tb_top 
    tb_top_dir = os.path.join(tb_dir, 'tb_top')
    os.makedirs(tb_top_dir, exist_ok=True)


    # system top: chip DUT instance, clocks/reset, UPF and DUT packages are hand work. Its text depends
    # only on the project name; everything module-dependent lives in the included component files
    top_tb_template = get_tb_top()
    content = top_tb_template.format(pid=pid)
    write_new(os.path.join(tb_top_dir, 'tb_top_'+pid+'.sv'), content)

    top_tb_template = get_tb_top_blk()
    for tls in tb_top_ls:
        if(tls ==pid): 
            continue
        content = top_tb_template.format(pid=tls)                  
        write_new(os.path.join(tb_top_dir, 'tb_top_'+tls+'.sv'), content)

    #update pkg
    for tls in adapter_ls:
        print(f"begin to update pkg for mudule "+tls)
        new_pkg=[]
        adapter_type=""
        for module in modules:
            module_name = module['name'].lower()
            if(module_name==tls):
                adapter_type = module['adapter_type']
                break
        
        skip_update=False
        with open(os.path.join(output_dir, "uvc", tls, "env", tls+"_pkg.sv"),mode='r' ,encoding='utf-8') as f:
            lines =f.readlines()
            #print("line",lines)
            for line in lines:
                if("_adapter" in line):
                    skip_update=True
                    break
            if(skip_update ==False):
                for line in lines:
                    if("env.sv" in line):
                        new_pkg.append(line)
                        new_pkg.append("`include \""+tls+"_reg2"+adapter_type+"_adapter.sv\"")
                    else:
                        new_pkg.append(line)
                    #print("new_pkg",new_pkg)   
            else:
                new_pkg=lines

        with open(os.path.join(output_dir, "uvc", tls, "env", tls+"_pkg.sv"),mode='w' ,encoding='utf-8') as f:    
            for newline in new_pkg:
                f.write(newline)
        print(f"update pkg done for mudule "+tls)

    filepath = os.path.join(tb_top_dir,  'README')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("This folder stores system,subsystem,block testbeach files")
    print(f"Generated: {filepath}")


    ## generate  cfg  (skeletons, filled by hand)
    cfg_dir = os.path.join(tb_dir, 'config')
    os.makedirs(cfg_dir, exist_ok=True)
    
    write_new(os.path.join(cfg_dir, 'xprop.cfg'), "merge = xmerge;")
    
    # system-level register init (+vcs+initreg+config, copied by wsim); one entry per line, no ";"
    write_new(os.path.join(cfg_dir, 'initreg.cfg'), "modtree tb_top 0 random\n")

    write_new(os.path.join(cfg_dir, 'coverage.cfg'), "+tree tb_top")

    write_new(os.path.join(cfg_dir, 'specify.cfg'), "//tree {xx} {noSpecify};\n//instance {TB.xx} {noSpecify};")
    
    write_new(os.path.join(cfg_dir, 'async_lst.cfg'), "//timing.cfg\n//instance {tb_top.xx} {noTiming};")




    ## generate  filelist 
    filelist = os.path.join(tb_dir, 'filelist')
    os.makedirs(filelist, exist_ok=True)
  
    f_template = get_top_f()
    
    for ls in tb_top_ls:
        content = f_template.format(pid=ls)
        write_new(os.path.join(filelist, 'tb_top_'+ls+'.f'), content)

        if(ls!=pid):
            content=get_blk_uvm_f()
            content=content.format(module_name=ls, **get_block_test_ral_snippets(ral_map.get(ls, True)))
            write_new(os.path.join(filelist, 'uvm_blk_'+ls+'.f'), content)

    # subsystem tb tops + filelists (member if_conn
    # files are reused, the subsystem DUT instance is hand work like everywhere)
    mods_by_name = {m['name'].lower(): m for m in modules}
    top_ral = bool(config.get('enable_ral', True))
    for ss in subsystem_facts(config):
        ss_name = ss['name']
        members = [mods_by_name[m] for m in ss['members']]
        sub_ral = top_ral and any(m.get('enable_ral', True) for m in members)
        if_instances, vif_declares, vif_inits, vif_sets = [], [], [], []
        clk_assigns, rst_sets, rst_clears, if_conn_includes = [], [], [], []
        for m in members:
            mn = m['name'].lower()
            if_instances.append(f"    {mn}_if            {mn}_pif();")
            vif_declares.append(f"    virtual  {mn}_if   {mn}_vif;")
            vif_inits.append(f"        {mn}_vif = {mn}_pif;")
            vif_sets.append(f"        uvm_config_db#(virtual interface {mn}_if)::set(uvm_root::get(),\"*\",\"{mn}_vif\", {mn}_vif);")
            clk_assigns.append(f"    assign {mn}_pif.clk = tb_clk;")
            rst_sets.append(f"        {mn}_pif.rst = 1'b1;")
            rst_clears.append(f"        {mn}_pif.rst = 1'b0;")
            if_conn_includes += ["    `ifndef GPL_SIM", f"        `include \"{mn}_if_conn.sv\"", "    `else",
                                 f"        `include \"{mn}_if_conn_gpls.sv\"", "    `endif", ""]
        content = get_tb_top_subsys_template().format(
            ss=ss_name,
            if_instances='\n'.join(if_instances),
            vif_declares='\n'.join(vif_declares),
            vif_inits='\n'.join(vif_inits),
            vif_sets='\n'.join(vif_sets),
            clk_assigns='\n'.join(clk_assigns),
            rst_sets='\n'.join(rst_sets),
            rst_clears='\n'.join(rst_clears),
            if_conn_includes='\n'.join(if_conn_includes).rstrip())
        write_new(os.path.join(tb_top_dir, 'tb_top_'+ss_name+'.sv'), content)

        content = f_template.format(pid=ss_name)
        write_new(os.path.join(filelist, 'tb_top_'+ss_name+'.f'), content)
        member_uvm_f = [f"-f ../../../verify/uvc/{m['name'].lower()}/script/uvm.f" for m in members]
        content = get_subsys_uvm_f().format(
            ss=ss_name,
            member_uvm_f='\n'.join(member_uvm_f),
            **get_block_test_ral_snippets(sub_ral))
        write_new(os.path.join(filelist, 'uvm_subsys_'+ss_name+'.f'), content)

    rtl_file_lst = get_rtl_file_lst()

    for ls in ["rtl_file_lst","gate_file_lst","ip_file_lst","gate_ip_file_lst"]:
        if(ls=="rtl_file_lst"):
            content = rtl_file_lst.format(kind="RTL")
        elif((ls=="gate_file_lst")):
            content = rtl_file_lst.format(kind="NETLIST")
        elif((ls=="ip_file_lst")): 
            content = rtl_file_lst.format(kind="IP")
        else:
            content = rtl_file_lst.format(kind="IP NETLIST")


        # RTL/IP/netlist source lists: skeletons, filled by the design-input step
        write_new(os.path.join(filelist, ls+'.f'), content)

    lib_lst = get_lib_lst()
    for ls in ["lib_lst","gpls_lib_lst"]:
        write_new(os.path.join(filelist, ls+'.f'), lib_lst)

    inclue_dir = get_inclue_dir()
    write_new(os.path.join(filelist, 'include.f'), inclue_dir)

    glb_uvm_f = get_glb_uvm_f()
    content = glb_uvm_f.format(module_uvm_f='\n'.join(module_uvm_f),pid=pid,
                               **get_top_ral_snippets(config.get('enable_ral', True), env_name=config.get('env_name', 'top'),
                                                     hdl_path_root=config.get('ral_hdl_path_root') or 'tb_top'))
    filepath = os.path.join(filelist,  'uvm.f')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")

    filepath = os.path.join(filelist,  'README')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("This folder stores some compile-relative filelist")
    print(f"Generated: {filepath}")


    ## generate data 
    data_dir = os.path.join(tb_dir, 'data')
    os.makedirs(data_dir, exist_ok=True)
    filepath = os.path.join(data_dir,  'README')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("This folder stores data-type file,such database file or data-pool files")
    print(f"Generated: {filepath}")


    ## generate macro 
    macro_dir = os.path.join(tb_dir, 'macro')
    os.makedirs(macro_dir, exist_ok=True)

    tb_define = get_tb_define()
    content = tb_define.format(pid=pid)
                        
    filepath = os.path.join(macro_dir, 'tb_define.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")

    rtl_define = get_rtl_define()
                      
    write_new(os.path.join(macro_dir, 'rtl_define.f'), rtl_define)

    filepath = os.path.join(macro_dir,  'README')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("This folder stores some macro-relative files")
    print(f"Generated: {filepath}")


    ## generate coverage 
    cov_dir = os.path.join(tb_dir, 'coverage')
    os.makedirs(cov_dir, exist_ok=True)

    filepath = os.path.join(cov_dir,  'README')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("This folder stores coverage-relative files,such as exclude file from verdi")
    print(f"Generated: {filepath}")

    ## generate scripts 
    script_dir = os.path.join(tb_dir, 'scripts')
    os.makedirs(script_dir, exist_ok=True)

    filepath = os.path.join(script_dir,  'README')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("This folder stores functional-scripts files or others script tools")
    print(f"Generated: {filepath}")

def uvc_command(module, module_dir):
    """gen_uvc.py command line of one config module"""
    cmd = [sys.executable, os.path.join(SCRIPT_DIR, "gen_uvc.py"), "-n", module['name'].lower(), "-o", module_dir, "--yes"]
    return cmd + (["-t", module['adapter_type']] if module.get('adapter_type') else [])


def generate_uvc_modules(config, output_dir):
    """call gen_uvc.py generate UVC"""
    for module in config.get('modules', []):
        name = module['name'].lower()
        r = subprocess.run(uvc_command(module, os.path.join(output_dir, 'uvc', name)),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            raise RuntimeError("gen_uvc.py failed for module %s (exit %d):\n%s"
                               % (name, r.returncode, r.stdout.decode('utf-8', 'replace')))

def generate_testjson(config, output_dir):
    """generate test json and json file"""
  
    testjson_template=get_testjson_template()
    
    modules = config.get('modules', [])
    # module.json's "modules" map drives wsim/testjson2lst case selection (-m, -c, groups);
    # subsystem case files join the same map, so every regression entry point works unchanged
    entries = [m['name'].lower() for m in modules] + [ss['name'] for ss in subsystem_facts(config)]
    module_list=[]
    for idx, nm in enumerate(entries):
        sep = "" if idx == len(entries) - 1 else ","
        module_list.append(f"        \"{nm}\":\"case/{nm}.json\"{sep}")

    #print('\n'.join(module_list))
    content=testjson_template.format(modulelst='\n'.join(module_list))

    if(not os.path.isdir(output_dir)):
        print("create dir:"+output_dir)
        os.makedirs(output_dir)
    else:
        print(output_dir +" generation is skipped")
    with open(os.path.join(output_dir,'module.json'), 'w', encoding='utf-8') as f:
        f.write(content)

    module_dir = os.path.join(output_dir, 'case')
    if(not os.path.exists(module_dir)):
        os.makedirs(module_dir)
    else:
        print(module_dir+" generation is skipped")

    for module in modules:
        module_name = module['name'].lower()
        fname=module_name+".json"
        mcontent=get_mjson_template(bool(module.get('has_tb_top'))).format(module_name=module_name,
                                                                            module_name_upper=module_name.upper())
        write_new(os.path.join(module_dir,fname), mcontent)

    for ss in subsystem_facts(config):
        fname=ss['name']+".json"
        mcontent=get_subsys_mjson_template().format(ss=ss['name'], ss_upper=ss['name'].upper())
        write_new(os.path.join(module_dir,fname), mcontent)


        
def generate_interface(config, output_dir):
    """generate if_conn """

    modules = config.get('modules', [])  
    if_dir = os.path.join(output_dir, 'intf')
    if(not os.path.exists(if_dir)):
        os.makedirs(if_dir)
    else:
        print(if_dir+" generation is skipped")

    for module in modules:
        module_name = module['name'].lower()
        fname=module_name+"_if_conn.sv"
        if_template=get_if_coon_template()
        ifcontent=if_template.format(module_name=module_name)
        write_new(os.path.join(if_dir,fname), ifcontent)

        fname_gpls=module_name+"_if_conn_gpls.sv"
        if_template=get_if_coon_template()
        ifcontent=if_template.format(module_name=module_name)
        write_new(os.path.join(if_dir,fname_gpls), ifcontent)
    

    has_top_if_cfg = config["has_top_if_cfg"]
    if(has_top_if_cfg):
        # add top_if_connect or glb_if_connect
        module_name = "top"
        fname=module_name+"_if_conn.sv"    
        if_template=get_if_coon_template()
        ifcontent=if_template.format(module_name=module_name)
        write_new(os.path.join(if_dir,fname), ifcontent)

        fname_gpls=module_name+"_if_conn_gpls.sv"    
        if_template=get_if_coon_template()
        ifcontent=if_template.format(module_name=module_name)
        write_new(os.path.join(if_dir,fname_gpls), ifcontent)

def generate_base_sequence(config, output_dir):
    """generate base_sequence"""
    name = config['seq_name'].lower()
    name_upper = name.upper()
    env_name = config['env_name'].lower()
    pid = config['project_name'].lower()
    modules = config.get('modules', [])
    
    # generate virtual interface
    vif_declarations = []
    vif_get = []
    
    # generate config
    cfg_declarations = []
    cfg_get = []

    # generate  base_seq
    inlcude_module_base_seq = []

    #generate lib
    inlude_seq_lib = []

    if (config['has_top_if_cfg'] == True):
        vif_declarations.append(f"    virtual interface top_if top_vif;")
        vif_get.append(f"        if (!uvm_config_db #(virtual interface top_if)::get(m_sequencer, \"\", \"top_vif\", top_vif))")
        vif_get.append(f"            `uvm_error(\"TOP_VIF:ERROR\", \"VIF top_vif is missing from config_db\")")

    for module in modules:
        module_name = module['name'].lower()
        
        if module.get('has_interface', True):
            vif_declarations.append(f"    virtual interface {module_name}_if {module_name}_vif;")
            vif_get.append(f"        if (!uvm_config_db #(virtual interface {module_name}_if)::get(m_sequencer, \"\", \"{module_name}_vif\", {module_name}_vif))")
            vif_get.append(f"            `uvm_error(\"{module_name.upper()}_VIF:ERROR\", \"VIF {module_name}_vif is missing from config_db\")")
        
        if module.get('has_config', True):
            cfg_declarations.append(f"    {module_name}_pkg::{module_name}_base_cfg {module_name}_cfg_h;")
            cfg_declarations += ["`ifdef OPEN_EDA", f"    typedef {module_name}_pkg::{module_name}_base_cfg {module_name}_cfg_t;   // oEDA: no pkg-scoped type as a class-parameter argument", "`endif"]
            cfg_get.append("`ifdef OPEN_EDA")
            cfg_get.append(f"        if (!uvm_config_db #({module_name}_cfg_t)::get(m_sequencer, \"\", \"{module_name}_cfg\", {module_name}_cfg_h))begin")
            cfg_get.append("`else")
            cfg_get.append(f"        if (!uvm_config_db #({module_name}_pkg::{module_name}_base_cfg)::get(m_sequencer, \"\", \"{module_name}_cfg\", {module_name}_cfg_h))begin")
            cfg_get.append("`endif")
            cfg_get.append(f"            `uvm_warning(\"{module_name.upper()}_CFG:WARNING\", \"CFG {module_name}_cfg is missing from config_db,using default\")")
            cfg_get.append(f"            {module_name}_cfg_h = new();")
            cfg_get.append(f"        end")
        
        inlcude_module_base_seq.append(f"`include \"comm_{module_name}_methods.sv\"")
        inlude_seq_lib.append(f"`include \"{module_name}_seq.sv\"")

    template = get_base_sequence_template()
    content = template.format(
        name=name,
        name_upper=name_upper,
        env_name=env_name,
        env_name_upper=env_name.upper(),
        vif_declarations='\n'.join(vif_declarations),
        cfg_declarations='\n'.join(cfg_declarations),
        vif_get='\n'.join(vif_get),
        cfg_get='\n'.join(cfg_get),
        inlcude_module_base_seq='\n'.join(inlcude_module_base_seq),
        # wait_cycles/wait_rst_n need top_vif, which exists only with has_top_if_cfg
        top_if_tasks=(TOP_IF_SEQ_TASKS if config['has_top_if_cfg'] else ''),
        **get_top_ral_snippets(config.get('enable_ral', True), env_name=config.get('env_name', 'top'),
                                                     hdl_path_root=config.get('ral_hdl_path_root') or 'tb_top')
    )
    
    seq_dir = os.path.join(output_dir, 'seq')
    os.makedirs(seq_dir, exist_ok=True)
    
    filepath = os.path.join(seq_dir, f'{name}_seq.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")

    mtemplate=get_module_base_seq_template()
    for module in modules:
        module_name = module['name'].lower()
        content = mtemplate.format(name=module_name)
        filepath = os.path.join(seq_dir, f'comm_{module_name}_methods.sv')
        write_new(filepath, content)

    mtemplate=get_module_seq_template()
    for module in modules:
        module_name = module['name'].lower()
        content = mtemplate.format(name=module_name)
        filepath = os.path.join(seq_dir, f'{module_name}_seq.sv')
        write_new(filepath, content)

    # cfg init and exit seq
    mtemplate=get_naming_template()
    for naming in ["sys_init","exit_chk"]:
        content = mtemplate.format(name=naming)
        inlude_seq_lib.append(f"`include \"{naming}_seq.sv\"")
        # skeletons, filled by hand
        write_new(os.path.join(seq_dir, f'{naming}_seq.sv'), content)



    ltemplate=get_seq_lib_template()
    content = ltemplate.format(seq_name=name,inlude_seq_lib='\n'.join(inlude_seq_lib))
    filepath = os.path.join(seq_dir, pid+'_sequence_lib.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")


    #add blcok seq
    for module in modules:
        module_name = module['name'].lower()
        has_tb_top = module['has_tb_top']
        if(has_tb_top):
            ltemplate=get_block_base_sequence_template()
            content = ltemplate.format(name=module_name,name_upper=module_name.upper(),
                                       **get_block_test_ral_snippets(module.get('enable_ral', True)))

            filepath = os.path.join(seq_dir, module_name+'_block_base_seq.sv')
            write_new(filepath, content)

    # add subsystem base seqs (per-member vif/cfg fetch, chip RAL when any member uses it)
    mods_by_name = {m['name'].lower(): m for m in modules}
    top_ral = bool(config.get('enable_ral', True))
    for ss in subsystem_facts(config):
        members = [mods_by_name[m] for m in ss['members']]
        sub_ral = top_ral and any(m.get('enable_ral', True) for m in members)
        vif_declarations, vif_get, cfg_declarations, cfg_get = [], [], [], []
        for m in members:
            mn = m['name'].lower()
            if m.get('has_interface', True):
                vif_declarations.append(f"    virtual interface {mn}_if {mn}_vif;")
                vif_get.append(f"        if (!uvm_config_db #(virtual interface {mn}_if)::get(m_sequencer, \"\",\"{mn}_vif\", {mn}_vif))")
                vif_get.append(f"            `uvm_error(\"{mn.upper()}_VIF:ERROR\", \"VIF {mn}_vif is missing from config_db\")")
            if m.get('has_config', True):
                cfg_declarations.append(f"    {mn}_pkg::{mn}_base_cfg {mn}_cfg_h;")
                cfg_declarations += ["`ifdef OPEN_EDA", f"    typedef {mn}_pkg::{mn}_base_cfg {mn}_cfg_t;   // oEDA: no pkg-scoped type as a class-parameter argument", "`endif"]
                cfg_get += ["`ifdef OPEN_EDA",
                            f"        if (!uvm_config_db #({mn}_cfg_t)::get(m_sequencer, \"\", \"{mn}_cfg\", {mn}_cfg_h))begin",
                            "`else",
                            f"        if (!uvm_config_db #({mn}_pkg::{mn}_base_cfg)::get(m_sequencer, \"\", \"{mn}_cfg\", {mn}_cfg_h))begin",
                            "`endif",
                            f"            `uvm_warning(\"{mn.upper()}_CFG:WARNING\", \"CFG {mn}_cfg is missing from config_db,using default\")",
                            f"            {mn}_cfg_h = new();",
                            "        end"]
        content = get_subsys_base_seq_template().format(
            ss=ss['name'], ss_upper=ss['name'].upper(),
            vif_declarations='\n'.join(vif_declarations) or "    // (no member interfaces)",
            vif_get='\n'.join(vif_get) or "        // (no member interfaces)",
            cfg_declarations='\n'.join(cfg_declarations) or "    // (no member configs)",
            cfg_get='\n'.join(cfg_get) or "        // (no member configs)",
            **get_block_test_ral_snippets(sub_ral))
        filepath = os.path.join(seq_dir, ss['name']+'_subsys_base_seq.sv')
        write_new(filepath, content)



def generate_base_test(config, output_dir):
    """generate  base_test"""
    name = config['test_name'].lower()
    name_upper = name.upper()
    env_name = config['env_name'].lower()
    modules = config.get('modules', [])
    
    # generate virtual interface
    vif_declarations = []
    vif_get = []
    
    # generate config
    cfg_declarations = []
    cfg_create = []
    cfg_set = []
    
    # generate  random func
    randomize_declaration=[]
    randomize_functions = []
    randomize_calls = []
    # generate  override
    cfg_override_declarations=[]
    cfg_override_functions=[]

    if (config['has_top_if_cfg'] == True):
        vif_declarations.append(f"    virtual interface top_if top_vif;")
        vif_get.append(f"        if (!uvm_config_db #(virtual interface top_if)::get(this, \"\", \"top_vif\", top_vif))")
        vif_get.append(f"            `uvm_error(\"TOP_VIF:ERROR\", \"VIF top_vif is missing from config_db\")")

    for module in modules:
        module_name = module['name'].lower()
        
        if module.get('has_interface', True):
            vif_declarations.append(f"    virtual interface {module_name}_if {module_name}_vif;")
            vif_get.append(f"        if (!uvm_config_db #(virtual interface {module_name}_if)::get(this, \"\", \"{module_name}_vif\", {module_name}_vif))")
            vif_get.append(f"            `uvm_error(\"{module_name.upper()}_VIF:ERROR\", \"VIF {module_name}_vif is missing from config_db\")")
        
        if module.get('has_config', True):
            cfg_declarations.append(f"    {module_name}_pkg::{module_name}_base_cfg {module_name}_cfg_h;")
            cfg_declarations += ["`ifdef OPEN_EDA", f"    typedef {module_name}_pkg::{module_name}_base_cfg {module_name}_cfg_t;   // oEDA: no pkg-scoped type as a class-parameter argument", "`endif"]
            randomize_declaration.append(f"    extern virtual function void {module_name}_cfg_randomize();")
            cfg_override_declarations.append(f"    extern virtual function void set_{module_name}_cfg_type(input string {module_name}_cfg_override, bit replace=1);")
            cfg_create.append(f"        {module_name}_cfg_h = {module_name}_pkg::{module_name}_base_cfg::type_id::create(\"{module_name}_cfg_h\", this);")
            cfg_set += ["`ifdef OPEN_EDA", f"        uvm_config_db #({module_name}_cfg_t)::set(uvm_root::get(),\"*\", \"{module_name}_cfg\", {module_name}_cfg_h);", "`else",
                        f"        uvm_config_db #({module_name}_pkg::{module_name}_base_cfg)::set(uvm_root::get(),\"*\", \"{module_name}_cfg\", {module_name}_cfg_h);", "`endif"]
            
            randomize_calls.append(f"        {module_name}_cfg_randomize();")
            # generate  random function
            randomize_functions.append(f"function void base_test::{module_name}_cfg_randomize();")
            randomize_functions.append(f"    if({module_name}_cfg_h.randomize())")
            randomize_functions.append(f"        `uvm_info(get_type_name(),{module_name}_cfg_h.sprint(),UVM_MEDIUM)")
            randomize_functions.append(f"    else")
            randomize_functions.append(f"        `uvm_fatal(get_type_name(),\"{module_name}_cfg_h randomization failed\")")
            randomize_functions.append(f"endfunction")
            randomize_functions.append("")
            # generate override
            cfg_override_functions.append(f"function void base_test::set_{module_name}_cfg_type(input string {module_name}_cfg_override, bit replace=1);")
            cfg_override_functions.append(f"    set_type_override(\"{module_name}_base_cfg\", {module_name}_cfg_override, replace);")
            cfg_override_functions.append(f"endfunction")
            cfg_override_functions.append(f"")
    
            
    
    template = get_base_test_template()
    content = template.format(
        name=name,
        name_upper=name_upper,
        env_name=env_name,
        vif_declarations='\n'.join(vif_declarations),
        cfg_declarations='\n'.join(cfg_declarations),
        randomize_declaration='\n'.join(randomize_declaration),
        cfg_override_declarations='\n'.join(cfg_override_declarations),
        cfg_create='\n'.join(cfg_create),
        cfg_set='\n'.join(cfg_set),
        vif_get='\n'.join(vif_get),
        randomize_calls='\n'.join(randomize_calls),
        randomize_functions='\n'.join(randomize_functions),
        cfg_override_functions='\n'.join(cfg_override_functions)
    )
    
    test_dir = os.path.join(output_dir, 'test')
    os.makedirs(test_dir, exist_ok=True)
    
    filepath = os.path.join(test_dir, f'{name}_test.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")


    mtemplate=get_module_test_template()

    for module in modules:
        module_name = module['name'].lower()
        module_name_upper=module_name.upper()
        content = mtemplate.format(name=module_name)
        
        filepath = os.path.join(test_dir, f'{module_name}_test.sv')
        write_new(filepath, content)

    #add block test
    mtemplate=get_block_base_test_template()
    for module in modules:
        module_name = module['name'].lower()
        has_tb_top = module['has_tb_top']
        adapter_type = module['adapter_type']
        if(has_tb_top):
            adapter_sv = get_block_test_adapter_snippets(module_name, adapter_type, module.get('adapter_type', ''))
            content = mtemplate.format(name=module_name,name_upper=module_name.upper(),bus_type=adapter_type,
                                       **adapter_sv, **get_block_test_ral_snippets(module.get('enable_ral', True)))
            filepath = os.path.join(test_dir, module_name+'_block_base_test.sv')
            write_new(filepath, content)

    # add subsystem base tests (member envs created directly, drv_is_active per the
    # subsystem drive map, member adapters wired onto the one chip RAL model)
    mods_by_name = {m['name'].lower(): m for m in modules}
    top_ral = bool(config.get('enable_ral', True))
    for ss in subsystem_facts(config):
        ss_name = ss['name']
        members = [mods_by_name[m] for m in ss['members']]
        sub_ral = top_ral and any(m.get('enable_ral', True) for m in members)
        env_declarations, adapter_decls = [], []
        vif_declarations, vif_gets = [], []
        cfg_declarations = []
        randomize_declarations, cfg_override_declarations = [], []
        env_creates, cfg_creates, adapter_creates, adapter_connects = [], [], [], []
        randomize_functions, cfg_override_functions, randomize_calls = [], [], []
        for m in members:
            mn = m['name'].lower()
            bus = m.get('adapter_type', '')
            env_declarations.append(f"    {mn}_pkg::{mn}_env                      {mn}_env_h;")
            env_creates.append(f"        {mn}_env_h = {mn}_pkg::{mn}_env::type_id::create(\"{mn}_env_h\", this);")
            if mn in ss['drive']:
                env_creates.append(f"        {mn}_env_h.drv_is_active = UVM_ACTIVE; // drive member: its UVC drives the subsystem boundary")
            else:
                env_creates.append(f"        // {mn}: not in the drive map - stays monitor-only (passive)")
            if m.get('has_interface', True):
                vif_declarations.append(f"    virtual interface {mn}_if {mn}_vif;")
                vif_gets.append(f"        if (!uvm_config_db #(virtual interface {mn}_if)::get(this, \"\", \"{mn}_vif\", {mn}_vif))")
                vif_gets.append(f"            `uvm_error(\"{mn.upper()}_VIF:ERROR\", \"VIF {mn}_vif is missing from config_db\")")
            if m.get('has_config', True):
                cfg_declarations.append(f"    {mn}_pkg::{mn}_base_cfg {mn}_cfg_h;")
                cfg_declarations += ["`ifdef OPEN_EDA", f"    typedef {mn}_pkg::{mn}_base_cfg {mn}_cfg_t;   // oEDA: no pkg-scoped type as a class-parameter argument", "`endif"]
                randomize_declarations.append(f"    extern virtual function void {mn}_cfg_randomize();")
                cfg_override_declarations.append(f"    extern virtual function void set_{mn}_cfg_type(input string {mn}_cfg_override, bit replace=1);")
                cfg_creates.append(f"        {mn}_cfg_h = {mn}_pkg::{mn}_base_cfg::type_id::create(\"{mn}_cfg_h\", this);")
                cfg_creates += ["`ifdef OPEN_EDA", f"        uvm_config_db #({mn}_cfg_t)::set(uvm_root::get(),\"*\", \"{mn}_cfg\", {mn}_cfg_h);", "`else",
                                f"        uvm_config_db #({mn}_pkg::{mn}_base_cfg)::set(uvm_root::get(),\"*\", \"{mn}_cfg\", {mn}_cfg_h);", "`endif"]
                randomize_calls.append(f"        {mn}_cfg_randomize();")
                randomize_functions.append(f"function void {ss_name}_subsys_base_test::{mn}_cfg_randomize();")
                randomize_functions.append(f"    if({mn}_cfg_h.randomize())")
                randomize_functions.append(f"        `uvm_info(get_type_name(),{mn}_cfg_h.sprint(),UVM_MEDIUM)")
                randomize_functions.append(f"    else")
                randomize_functions.append(f"        `uvm_fatal(get_type_name(),\"{mn}_cfg_h randomization failed\")")
                randomize_functions.append("endfunction")
                randomize_functions.append("")
                cfg_override_functions.append(f"function void {ss_name}_subsys_base_test::set_{mn}_cfg_type(input string {mn}_cfg_override, bit replace=1);")
                cfg_override_functions.append(f"    set_type_override(\"{mn}_base_cfg\", {mn}_cfg_override, replace);")
                cfg_override_functions.append("endfunction")
                cfg_override_functions.append("")
            if bus and mn == ss['ral_frontdoor']:   # one bus sequencer per map: only the frontdoor member
                adapter_decls.append(f"    {mn}_pkg::{mn}_reg2{bus}_adapter   {mn}_adapter_h;")
                adapter_creates.append(f"        // create adapter for {mn}")
                adapter_creates.append(f"        {mn}_adapter_h = {mn}_pkg::{mn}_reg2{bus}_adapter::type_id::create(\"{mn}_adapter_h\", this);")
                adapter_connects.append(f"        ral.default_map.set_sequencer({mn}_env_h.vseqr_h, {mn}_adapter_h);")
        content = get_subsys_base_test_template().format(
            ss=ss_name, ss_upper=ss_name.upper(),
            env_declarations='\n'.join(env_declarations),
            adapter_decls='\n'.join(adapter_decls) or "    // no adapter: no ral_frontdoor member (backdoor / hdl_path only)",
            vif_declarations='\n'.join(vif_declarations) or "    // (no member interfaces)",
            cfg_declarations='\n'.join(cfg_declarations) or "    // (no member configs)",
            randomize_declarations='\n'.join(randomize_declarations) or "    // (no member configs)",
            cfg_override_declarations='\n'.join(cfg_override_declarations) or "    // (no member configs)",
            env_creates='\n'.join(env_creates),
            cfg_creates='\n'.join(cfg_creates) or "        // (no member configs)",
            adapter_creates='\n'.join(adapter_creates) or "        // no adapter: no ral_frontdoor member (backdoor / hdl_path only)",
            vif_gets='\n'.join(vif_gets) or "        // (no member interfaces)",
            adapter_connects='\n'.join(adapter_connects) or "        // not wired: no ral_frontdoor member - RAL map has no bus sequencer",
            randomize_calls='\n'.join(randomize_calls) or "        // (no member cfgs to randomize)",
            randomize_functions='\n'.join(randomize_functions) or "// (no member cfgs)",
            cfg_override_functions='\n'.join(cfg_override_functions) or "// (no member cfgs)",
            smoke_seqr=(ss['members'][0] + "_env_h.vseqr_h") if ss['members'] else "null",
            **get_block_test_ral_snippets(sub_ral))
        filepath = os.path.join(test_dir, ss_name+'_subsys_base_test.sv')
        write_new(filepath, content)

        




def generate_top_env(config, output_dir):
    """generate  top_env,top_pkg,top_vsqr,top_if..."""

    env_name = config['env_name'].lower()
    pid = config['project_name'].lower()
    test_name = config['test_name'].lower()
    modules = config.get('modules', [])

    # top_env   
    # generate env,sqr declarations 
    env_declarations = []
    envs_create = []
    vsqr_connect = []
    
    env_drv_mode = []

    for module in modules:
        module_name = module['name'].lower()
        
        env_declarations.append(f"\t{module_name}_env\t\t{module_name}_env_h;")
        envs_create.append(f"\t\t{module_name}_env_h = {module_name}_env::type_id::create(\"{module_name}_env_h\", this);")
        vsqr_connect.append(f"\t\tvseqr_h.{module_name}_seqr_h= {module_name}_env_h.vseqr_h;")
        if(module['is_active']):
            env_drv_mode.append(f"\t\t{module_name}_env_h.drv_is_active = UVM_ACTIVE ;")

    template = get_top_env_template()
    content = template.format(
        env_name=env_name,
        env_name_upper=env_name.upper(),
        env_declarations='\n'.join(env_declarations),
        envs_create='\n'.join(envs_create),
        vsqr_connect='\n'.join(vsqr_connect),
        env_drv_mode='\n'.join(env_drv_mode),
        **get_top_ral_snippets(config.get('enable_ral', True), env_name=config.get('env_name', 'top'),
                                                     hdl_path_root=config.get('ral_hdl_path_root') or 'tb_top'),
        **get_top_frontdoor_snippets(config)
    )
    
    env_dir = os.path.join(output_dir, 'env')
    os.makedirs(env_dir, exist_ok=True)
    
    filepath = os.path.join(env_dir, f'{env_name}_env.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")


    # top_pkg
    import_module_pkg=[]
    include_mudule_test=[]

    for module in modules:
        module_name = module['name'].lower()
        import_module_pkg.append(f"  import {module_name}_pkg::*;")
        include_mudule_test.append(f'''  `include "{module_name}_test.sv"''')
        
        
    top_pkg_template=get_top_pkg_template()
    content = top_pkg_template.format(
        pid=pid,
        env_name=env_name,
        test_name=test_name,
        import_module_pkg='\n'.join(import_module_pkg),
        include_mudule_test='\n'.join(include_mudule_test)
    )

    filepath = os.path.join(env_dir, f'top_pkg.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")

    #top vitual sequencer
    seqr_declaration=[]
    seqr_automation=[]

    for module in modules:
        module_name = module['name'].lower()
        seqr_declaration.append(f"  {module_name}_sequencer\t\t{module_name}_seqr_h;")
        seqr_automation.append(f"    `uvm_field_object({module_name}_seqr_h, UVM_ALL_ON)")    
    top_vsqr_template=get_top_vsqr_template()
    content = top_vsqr_template.format(
        seqr_declaration='\n'.join(seqr_declaration),
        seqr_automation='\n'.join(seqr_automation),
        **get_top_ral_snippets(config.get('enable_ral', True), env_name=config.get('env_name', 'top'),
                                                     hdl_path_root=config.get('ral_hdl_path_root') or 'tb_top')
    )

    filepath = os.path.join(env_dir, f'top_vseqr.sv')
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Generated: {filepath}")


    # top_if   
    has_top_if_cfg = config["has_top_if_cfg"]
    if(has_top_if_cfg):
        tif_template=get_tif_template()
        if_content= tif_template.format(name="top")
        filepath = os.path.join(env_dir, 'top_if.sv')
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(if_content)
        # filled by hand, included by top_if.sv
        write_new(os.path.join(env_dir, 'top_if_pc.sv'), TOP_IF_PC_SKELETON)

    # system-level scoreboard / coverage: skeletons, filled by hand
    write_new(os.path.join(env_dir, 'top_scoreboard.sv'), get_top_sb_skeleton(env_name, modules))
    write_new(os.path.join(env_dir, 'top_coverage.sv'), get_top_cov_skeleton(env_name, modules))
        

def generate_default_config():
    """generate default cfg"""
    return {
        "project_name": "soc",
        "seq_name": "base",
        "test_name": "base",
        "env_name": "top",
        "has_top_if_cfg":  True,
        "enable_ral": True,
        "ral_frontdoor": "",
        "ral_hdl_path_root": "tb_top",
        "subsystems": [],
        # neutral example modules, one per knob combination: passive RAL-only,
        # active block-level without RAL, active block-level with a bus adapter
        "modules": [
            {
                "name": "mod_a",
                "has_interface": True,
                "has_config": True,
                "has_tb_top": False,
                "is_active": False,
                "adapter_type": "",
                "enable_ral": True
            },
            {
                "name": "mod_b",
                "has_interface": True,
                "has_config": True,
                "has_tb_top": True,
                "is_active": True,
                "adapter_type": "",
                "enable_ral": False
            },
            {
                "name": "mod_c",
                "has_interface": True,
                "has_config": True,
                "has_tb_top": True,
                "is_active": True,
                "adapter_type": "apb",
                "enable_ral": True
            }
        ]
    }

def main():
    parser = argparse.ArgumentParser(
        description='UVM Environment Auto Generation Script'
    )
    parser.add_argument('-c', '--config', default=None, 
                        help='Configuration JSON file')
    parser.add_argument('-o', '--output', default=VERIFY_DIR,
                        help='Output directory (default: the verify/ tree this script lives in)')
    parser.add_argument('--gcfg', action='store_true',
                        help='Generate default config file')
    parser.add_argument('--guvc', action='store_true',
                        help='Generate UVC modules using gen_uvc.py')
    parser.add_argument('--overwrite', action='store_true',default=False,
                        help='With --guvc: replace the files of existing uvc/<mod>/ instead of merging - hand edits in '
                             'them are LOST. Lists the files with hand edits and stops; --yes rewrites them')
    parser.add_argument('--dry-run', action='store_true', default=False,
                        help='Show what a run would do to every file, write nothing')
    parser.add_argument('--base-from', default=None, metavar='DIR',
                        help='For an environment without .gen_base/ (generated by an older generator): a tree the older '
                             'generator wrote for the same config, used as the original text of the merge')
    parser.add_argument('--prune', action='store_true', default=False,
                        help='List module files whose module is gone from the config')
    parser.add_argument('--yes', action='store_true', default=False,
                        help='With --prune: actually delete the listed orphan files/dirs; '
                             'with --overwrite: actually rewrite the listed UVC files')
    
    args = parser.parse_args()
    if args.prune:
        if not args.config:
            print('--prune requires -c <config>')
            sys.exit(1)
        prune_orphans(parse_config(args.config), os.path.abspath(args.output), args.yes)
        return
    
    if args.gcfg:
        config = generate_default_config()
        #config_file = os.path.join(args.output, 'json/uvm_env_config_template.json')
        config_file = os.path.join(args.output, 'script/uvm_env_config_template.json')
        if os.path.exists(config_file):
            print("STOPPED, nothing written: %s exists (it holds the confirmed environment config). "
                  "Use -o <dir> for a default config somewhere else." % config_file)
            sys.exit(1)
        os.makedirs(os.path.dirname(config_file), exist_ok=True)
        with open(config_file, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=2)
        print(f"Generated default config: {config_file}")
        print("Please modify the config file and run again with -c option")
        return
    
    if args.config:
        config = parse_config(args.config)
        check_config(config)
    else:
        config = generate_default_config()
    
    if args.overwrite and not args.guvc:
        print("ERROR: --overwrite only applies to --guvc")
        sys.exit(1)
    if args.base_from and not os.path.isdir(args.base_from):
        print("ERROR: --base-from %s is no directory" % args.base_from)
        sys.exit(1)
    print("UVM environment of %s -> %s" % (config['project_name'], args.output))
    try:
        rc = install(generate_all(config, args.guvc), args)
    except RuntimeError as e:
        print("ERROR, nothing written: %s" % e)
        rc = 1
    sys.exit(rc)


def generate_all(config, with_uvc):
    """{path relative to verify/: bytes} of everything the config generates, written to a scratch tree first"""
    stage = tempfile.mkdtemp(prefix='gen_uvm_env_')
    try:
        generate_uvc_modules(config, stage)      # always: generate_tb_top completes <mod>_pkg.sv
        with contextlib.redirect_stdout(io.StringIO()):
            generate_testjson(config=config, output_dir=os.path.join(stage, "json"))
            generate_interface(config, stage)
            generate_base_sequence(config, stage)
            generate_top_env(config, stage)
            generate_base_test(config, stage)
            generate_tb_top(config, stage)
        new = read_tree(stage)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {p: t for p, t in new.items() if with_uvc or not p.startswith('uvc/')}


# ------------------------------------------------------------------ install: 3-way merge into the environment
BASE_DIR = '.gen_base'      # the generator output of the last run, committed with the environment
CONFLICT = '.gen-new'       # suffix of the merged text a person has to finish

# Rewritten on every run by the generator versions that kept no .gen_base/: without a base a difference
# in them may be an old template or a hand edit, so the new text is laid next to the file.
OLD_ASSEMBLY = re.compile(r'(env/top_(env|vseqr|pkg|if)\.sv|test/base_test\.sv|seq/base_seq\.sv|seq/\w+_sequence_lib\.sv|'
                          r'json/module\.json|tb_top/filelist/uvm\.f|tb_top/macro/tb_define\.sv|tb_top/component/.*)$')


def read_bytes(path):
    """Content with LF line ends, None when the file is missing"""
    try:
        with open(path, 'rb') as f:
            return f.read().replace(b'\r\n', b'\n')
    except (IOError, OSError):
        if os.path.lexists(path):
            raise RuntimeError("cannot read %s" % path)
        return None


def read_tree(root):
    out = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root).replace(os.sep, '/')] = read_bytes(p)
    return out


def write_bytes(path, text):
    """Write LF text, keeping the CRLF line ends of an existing file"""
    try:
        with open(path, 'rb') as f:
            if b'\r\n' in f.read():
                text = text.replace(b'\n', b'\r\n')
    except (IOError, OSError):
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'wb') as f:
        f.write(text)


def merge3(cur, base, new):
    """git merge-file -> (merged text, True when edits overlap)"""
    d = tempfile.mkdtemp(prefix='gen_merge_')
    try:
        paths = []
        for n, t in (('current', cur), ('base', base), ('generator', new)):
            paths.append(os.path.join(d, n))
            with open(paths[-1], 'wb') as f:
                f.write(t)
        try:
            r = subprocess.run(['git', 'merge-file', '-p', '-L', 'current file', '-L', 'last generator output',
                                '-L', 'new generator output'] + paths, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            raise RuntimeError("git merge-file cannot be started: %s" % e)
        if not 0 <= r.returncode <= 127:         # 1..127: number of conflicts
            raise RuntimeError("git merge-file failed: %s" % r.stderr.decode('utf-8', 'replace').strip())
        return r.stdout, r.returncode > 0
    finally:
        shutil.rmtree(d, ignore_errors=True)


def plan_file(path, cur, base, new, replace):
    """(state, text for the file or None, text for <file>.gen-new or None)"""
    if cur is None:
        return ('generated', new, None) if base is None else ('deleted', None, None)
    if cur == new:
        return 'unchanged', None, None
    if replace or cur == base:
        return 'updated', new, None
    if base is None:
        return 'nobase', None, (new if OLD_ASSEMBLY.match(path) else None)
    if base == new:
        return 'kept', None, None
    merged, overlap = merge3(cur, base, new)
    if overlap:
        return 'conflict', None, merged
    return ('kept', None, None) if merged == cur else ('merged', merged, None)


STATES = (  # state, listed file by file, heading
    ('generated', True, 'Generated'),
    ('updated', True, 'Updated (no hand edits)'),
    ('merged', True, 'Merged (hand edits kept)'),
    ('unchanged', False, 'Unchanged'),
    ('kept', False, 'Kept (hand edits, nothing new from the generator)'),
    ('deleted', True, 'Left out: deleted by hand (to get one back, delete its copy under %s/ and rerun)' % BASE_DIR),
    ('nobase', True, 'Kept as they are: they differ from the generator output and %s/ has no original to merge with '
                     '(--base-from)' % BASE_DIR),
    ('conflict', True, 'CONFLICT: a hand edit and a generator change overlap; the file is untouched'),
)


def install(new, args):
    """Bring the generator output into args.output; returns the exit status (0 done, 3 a person has to finish files)"""
    out = args.output
    full = lambda *p: os.path.join(out, *p)
    base = read_tree(full(BASE_DIR))
    open_ = sorted(p + CONFLICT for p in set(new) | set(base) if os.path.exists(full(p + CONFLICT)))
    if open_:
        print("STOPPED, nothing written: finish the merge of the last run first - bring what is needed from each file "
              "below into the file next to it, then delete it:")
        for p in open_:
            print("  " + p)
        return 1
    older = read_tree(args.base_from) if args.base_from else {}

    plan, lost = {}, []
    for p in sorted(new):
        cur, org = read_bytes(full(p)), base.get(p, older.get(p))
        replace = args.overwrite and p.startswith('uvc/')
        plan[p] = plan_file(p, cur, org, new[p], replace)
        if replace and cur is not None and cur not in (org, new[p]):
            lost.append(p)
    if lost and not args.dry_run:
        for p in lost:
            print("  %s %s" % ("rewrite" if args.yes else "would rewrite", p))
        if not args.yes:
            print("STOPPED, nothing written: --overwrite replaces the %d file(s) above, which hold hand-written code. "
                  "Commit or save them, then rerun with --yes." % len(lost))
            return 1

    if not args.dry_run:
        for p, (state, text, beside) in sorted(plan.items()):
            if text is not None:
                write_bytes(full(p), text)
            if beside is not None:
                write_bytes(full(p + CONFLICT), beside)
            if base.get(p) != new[p]:
                write_bytes(full(BASE_DIR, p), new[p])

    print("Dry run, nothing written" if args.dry_run else "Done")
    for state, listed, head in STATES:
        paths = [p for p in sorted(plan) if plan[p][0] == state]
        if paths:
            print("%4d  %s" % (len(paths), head))
        for p in paths if listed or args.dry_run else []:
            print("        " + p)
    gone = sorted(p for p in base if p not in new and (args.guvc or not p.startswith('uvc/')) and os.path.exists(full(p)))
    if gone:
        print("%4d  No longer generated by this config (a removed module or subsystem: --prune; else delete the file and "
              "its copy under %s/)" % (len(gone), BASE_DIR))
        for p in gone:
            print("        " + p)
    todo = [p + CONFLICT for p in sorted(plan) if plan[p][2] is not None]
    if todo:
        print("TO DO: %d file(s) %s to finish by hand: bring what is needed into the file next to it, then delete it. "
              "The next run refuses to start while one is left." % (len(todo), "would be left" if args.dry_run else "are left"))
        for p in todo:
            print("        " + p)
        return 3
    return 0


TOP_IF_PC_SKELETON = '''// top_if_pc.sv - included inside interface top_if (env/top_if.sv).
// Skeleton of gen_uvm_env.py, filled by hand: project-level
// signals of the top interface, system-level assertions and interface coverage. SVA is VCS-only:
// wrap it in `ifndef OPEN_EDA ... `endif (dual-track rule, .claude/rules/oeda-verilator.md).
// Every assertion with a trigger (a |-> b) has a cover property of that scenario:
//   a_<x>: assert property (@(posedge clk) disable iff (rst) a |-> b);
//   c_<x>: cover property (@(posedge clk) disable iff (rst) a ##0 b);
'''


def _sys_examples(modules, fmt):
    mods = [m['name'].lower() for m in modules] or ['<mod>']
    return '\n'.join(fmt.format(m=m) for m in mods)


def get_top_sb_skeleton(env_name, modules):
    """env/top_scoreboard.sv: the system-level (cross-UVC) scoreboard, a skeleton."""
    return '''`ifndef __TOP_SCOREBOARD__SV__
`define __TOP_SCOREBOARD__SV__

// System-level (cross-UVC) scoreboard. Skeleton of gen_uvm_env.py, filled by
// hand. The generated {env}_env creates it as top_scoreboard_h; it connects
// itself to the module monitors in connect_phase (every component is built by then).
// A system reference model is a member of this class; larger helper classes go in their own
// files under env/ and are `included here.
typedef class {env}_env;

class top_scoreboard extends uvm_scoreboard;

  `uvm_component_utils(top_scoreboard)
  string report_id = "top_scoreboard";
  {env}_env env_h;

  // one analysis fifo per monitored stream, e.g.
{decl}

  function new(string name = "top_scoreboard", uvm_component parent = null);
    super.new(name, parent);
  endfunction

  function void build_phase(uvm_phase phase);
    super.build_phase(phase);
{build}
  endfunction

  function void connect_phase(uvm_phase phase);
    super.connect_phase(phase);
    if (!$cast(env_h, get_parent()))
      `uvm_fatal(report_id, "parent is not {env}_env")
{conn}
  endfunction

  task run_phase(uvm_phase phase);
    // take items from the fifos and compare across the streams (empty skeleton: no checks)
  endtask

endclass
`endif // __TOP_SCOREBOARD__SV__
'''.format(env=env_name,
           decl=_sys_examples(modules, "  // uvm_tlm_analysis_fifo #({m}_item) {m}_fifo;"),
           build=_sys_examples(modules, '    // {m}_fifo = new("{m}_fifo", this);'),
           conn=_sys_examples(modules, "    // env_h.{m}_env_h.{m}_agent_h.{m}_monitor_h.{m}_monitor_main_ap.connect({m}_fifo.analysis_export);"))


def get_top_cov_skeleton(env_name, modules):
    """env/top_coverage.sv: system-level (cross-module) functional coverage, a skeleton."""
    return '''`ifndef __TOP_COVERAGE__SV__
`define __TOP_COVERAGE__SV__

// System-level (cross-module) functional coverage. Skeleton of gen_uvm_env.py, filled
// by hand. The generated {env}_env creates it as top_coverage_h;
// it connects itself to the module monitors in connect_phase. Per-module coverage stays in
// each UVC; this class holds what crosses modules (concurrent traffic, interrupts x bus state,
// reset behaviour). Covergroups are collected on VCS only (oEDA parses them).
typedef class {env}_env;

class top_coverage extends uvm_component;

  `uvm_component_utils(top_coverage)
  string report_id = "top_coverage";
  {env}_env env_h;

  // one analysis fifo per sampled stream, e.g.
{decl}

  // covergroup sys_cg; ... endgroup

  function new(string name = "top_coverage", uvm_component parent = null);
    super.new(name, parent);
    // sys_cg = new();
  endfunction

  function void build_phase(uvm_phase phase);
    super.build_phase(phase);
{build}
  endfunction

  function void connect_phase(uvm_phase phase);
    super.connect_phase(phase);
    if (!$cast(env_h, get_parent()))
      `uvm_fatal(report_id, "parent is not {env}_env")
{conn}
  endfunction

  task run_phase(uvm_phase phase);
    // take items from the fifos and sample the covergroups (empty skeleton: nothing sampled)
  endtask

endclass
`endif // __TOP_COVERAGE__SV__
'''.format(env=env_name,
           decl=_sys_examples(modules, "  // uvm_tlm_analysis_fifo #({m}_item) {m}_fifo;"),
           build=_sys_examples(modules, '    // {m}_fifo = new("{m}_fifo", this);'),
           conn=_sys_examples(modules, "    // env_h.{m}_env_h.{m}_agent_h.{m}_monitor_h.{m}_monitor_main_ap.connect({m}_fifo.analysis_export);"))


def write_new(filepath, content):
    """Write one generated file (into the staging tree; install() brings it into the environment)"""
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    print("Generated: %s" % filepath)


def prune_orphans(config, output_dir, do_delete):
    """Remove the files of a module, with their copies in .gen_base/, whose module is gone from the config (plus subsystem
    files whose subsystem is gone). Paths are fully derived from the name, so the
    filesystem itself is the manifest: module names come from the uvc/ dirs, subsystem
    names from their uvm_subsys_<ss>.f filelists."""
    mods = {m['name'].lower() for m in config.get('modules', [])}
    subs = {s['name'] for s in subsystem_facts(config)}
    patterns = [
        'uvc/{}', 'seq/{}_seq.sv', 'seq/{}_block_base_seq.sv', 'seq/comm_{}_methods.sv',
        'seq/{}_subsys_base_seq.sv',
        'test/{}_test.sv', 'test/{}_block_base_test.sv', 'test/{}_subsys_base_test.sv',
        'json/case/{}.json',
        'tb_top/tb_top/tb_top_{}.sv', 'tb_top/filelist/uvm_blk_{}.f',
        'tb_top/filelist/uvm_subsys_{}.f', 'tb_top/filelist/tb_top_{}.f',
        'intf/{}_if_conn.sv', 'intf/{}_if_conn_gpls.sv',
    ]
    import shutil
    orphans = []
    known = set()
    for uvc in (os.path.join(output_dir, 'uvc'), os.path.join(output_dir, BASE_DIR, 'uvc')):
        if os.path.isdir(uvc):
            known.update(os.listdir(uvc))
    fl_dir = os.path.join(output_dir, 'tb_top', 'filelist')
    if os.path.isdir(fl_dir):
        for fn in os.listdir(fl_dir):
            if fn.startswith('uvm_subsys_') and fn.endswith('.f'):
                known.add(fn[len('uvm_subsys_'):-2])
    ormods = known - mods - subs - {'README'}
    for m in sorted(ormods):
        for pat in patterns:
            t = pat.format(m)
            for fp in (os.path.join(output_dir, t), os.path.join(output_dir, t + CONFLICT),
                       os.path.join(output_dir, BASE_DIR, t)):
                if os.path.isfile(fp):
                    orphans.append(fp)
                elif os.path.isdir(fp):
                    orphans.append(fp + os.sep)
    if not orphans:
        print("prune: no orphans")
        return
    for fp in orphans:
        print(('prune: orphan ' + fp) if do_delete else ('orphan (use --yes to delete): ' + fp))
    if do_delete:
        for fp in orphans:
            if fp.endswith(os.sep):
                shutil.rmtree(fp.rstrip(os.sep))
            else:
                os.remove(fp)
        print("prune: %d item(s) deleted" % len(orphans))


def parse_config(config_file):
    with open(config_file, 'r', encoding='utf-8') as f:
        return json.load(f)


def subsystem_facts(config):
    """Normalised subsystem entries from the config (single home, also used by
    config_view.py): [{name, members, drive, desc, ral_frontdoor}]. 'drive' lists the members that
    receive EXTERNAL stimulus at the subsystem boundary (their UVC drives, like a
    block test); members not in 'drive' are passive (monitor-only, driven through
    the subsystem-internal interconnect). 'drive' defaults to all members.
    'ral_frontdoor' = the member whose adapter + sequencer carry register access (the chip
    map takes ONE bus sequencer): the entry's value, else the only member with an
    adapter_type when it is a drive member, else '' (backdoor only). Rules: config_errors()."""
    adapters = {str(m.get('name', '')).lower() for m in config.get('modules', []) if m.get('adapter_type')}
    out = []
    for ss in config.get('subsystems', []) or []:
        name = str(ss.get('name', '')).lower()
        members = [str(m).lower() for m in (ss.get('members') or [])]
        drive = ss.get('drive')
        if drive is None:
            drive = list(members)
        else:
            drive = [str(d).lower() for d in drive]
        fd = str(ss.get('ral_frontdoor') or '').lower()
        if not fd:
            ad = [m for m in members if m in adapters]
            fd = ad[0] if len(ad) == 1 and ad[0] in drive else ''
        if not config.get('enable_ral', True):
            fd = ''
        out.append({"name": name, "members": members, "drive": drive,
                    "desc": str(ss.get('desc') or '').strip(), "ral_frontdoor": fd})
    return out


def config_errors(config):
    """Generator-enforced config rules, as a list of messages (empty = valid). Also used by
    config_view.py. The reg2<bus> adapter converts uvm_reg front-door access to bus
    transactions; it is meaningless without the RAL model, so adapter_type implies enable_ral."""
    errs = []
    hp = config.get('ral_hdl_path_root') or 'tb_top'
    if not isinstance(hp, str) or not re.fullmatch(r'[A-Za-z_]\w*(\[\d+\])?(\.[A-Za-z_]\w*(\[\d+\])?)*', hp):
        errs.append("ral_hdl_path_root '%s' is not a hierarchical path (inst.inst[N]...) - the chip RAL "
                    "model's backdoor root, e.g. tb_top.u_chip" % hp)
    pid = str(config.get('project_name', '')).lower()
    mod_names = {str(m.get('name', '')).lower() for m in config.get('modules', [])}
    seen_ss, ss_owner = set(), {}
    for ss in config.get('subsystems', []) or []:
        name = str(ss.get('name', '')).lower()
        if not re.fullmatch(r'[a-z_][a-z0-9_]*', name):
            errs.append("subsystem name '%s' is not a lower-case identifier (it prefixes classes, "
                        "files and the subsystem tb top tb_top_%s.sv)" % (name, name))
        if name == pid or name in mod_names:
            errs.append("subsystem name '%s' collides with the project or a module name - "
                        "tb_top_<name>.sv and the class prefixes would clash" % name)
        if name in seen_ss:
            errs.append("subsystem '%s' is listed twice" % name)
        seen_ss.add(name)
        members = [str(m).lower() for m in (ss.get('members') or [])]
        if not members:
            errs.append("subsystem '%s' has no members" % name)
        for m in members:
            if m not in mod_names:
                errs.append("subsystem %s: member '%s' is not a module of the config" % (name, m))
            elif m in ss_owner:
                errs.append("module '%s' belongs to subsystems %s and %s (one subsystem per module)"
                            % (m, ss_owner[m], name))
            else:
                ss_owner[m] = name
        drive = ss.get('drive')
        if drive is not None:
            for d in (str(x).lower() for x in drive):
                if d not in members:
                    errs.append("subsystem %s: drive entry '%s' is not a member "
                                "(drive = the externally driven members)" % (name, d))
        drive_l = members if drive is None else [str(x).lower() for x in drive]
        by = {str(m.get('name', '')).lower(): m for m in config.get('modules', [])}
        ad_members = [m for m in members if by.get(m, {}).get('adapter_type')]
        fd = str(ss.get('ral_frontdoor') or '').lower()
        if fd:
            if fd not in members:
                errs.append("subsystem %s: ral_frontdoor '%s' is not a member" % (name, fd))
            elif fd not in ad_members:
                errs.append("subsystem %s: ral_frontdoor '%s' has no adapter_type - the frontdoor needs its "
                            "reg2<bus> adapter" % (name, fd))
            elif fd not in drive_l:
                errs.append("subsystem %s: ral_frontdoor '%s' is not in drive - its driver is off "
                            "(monitor-only); add it to drive" % (name, fd))
            if not config.get('enable_ral', True):
                errs.append("subsystem %s: ral_frontdoor is set but top-level enable_ral is false" % name)
        elif len(ad_members) > 1 and config.get('enable_ral', True):
            errs.append("subsystem %s: members %s all have adapters, but the chip map takes ONE bus sequencer - "
                        "set the entry's ral_frontdoor to the member that carries register access"
                        % (name, ", ".join(ad_members)))
    for module in config.get('modules', []):
        name = module.get('name', '?')
        if module.get('has_tb_top') and str(name).lower() == pid:
            errs.append("module '%s' sets has_tb_top=true but has the project's name; its block top would be "
                        "tb_top/tb_top/tb_top_%s.sv, which is the system top - rename the module (or the project)"
                        % (name, pid))
        adapter_type = module.get('adapter_type', '')
        enable_ral = module.get('enable_ral', True)
        if adapter_type and not enable_ral:
            errs.append("module '%s' sets adapter_type='%s' but enable_ral=false; "
                        "an adapter without a RAL model is not supported. "
                        "Set adapter_type to \"\", or enable_ral to true." % (name, adapter_type))
    fd = config.get('ral_frontdoor', '') or ''
    if fd:
        m = next((x for x in config.get('modules', []) if str(x.get('name', '')).lower() == str(fd).lower()), None)
        if m is None:
            errs.append("ral_frontdoor '%s' is not a module of the config (it names the module whose "
                        "UVC carries system-level register access)" % fd)
        else:
            if not config.get('enable_ral', True):
                errs.append("ral_frontdoor '%s' is set but top-level enable_ral is false - no chip model to wire" % fd)
            if not m.get('adapter_type'):
                errs.append("ral_frontdoor '%s': the module has no adapter_type - the frontdoor needs its "
                            "reg2<bus> adapter" % fd)
            if not m.get('is_active'):
                errs.append("ral_frontdoor '%s': the module is passive at system level (is_active=false) - "
                            "the frontdoor needs its driver; set is_active to true" % fd)
    if not config.get('enable_ral', True):
        for module in config.get('modules', []):
            name = module.get('name', '?')
            if module.get('enable_ral', True):
                errs.append("config top-level enable_ral is false but module '%s' sets "
                            "enable_ral=true; the system flow has one chip-level model, a module "
                            "cannot keep RAL when the chip has none." % name)
            if module.get('adapter_type', ''):
                errs.append("config top-level enable_ral is false but module '%s' sets "
                            "adapter_type='%s'; set adapter_type to \"\"." % (name, module.get('adapter_type')))
    return errs


def check_config(config):
    errs = config_errors(config)
    if errs:
        print("ERROR: " + errs[0])
        sys.exit(1)


if __name__ == '__main__':
    main()
