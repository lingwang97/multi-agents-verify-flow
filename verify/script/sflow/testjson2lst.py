import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import json
from optparse import OptionParser
import sys
import re

filename="./test.json"

class JsonHighLevelStruct():
  uvmMacroOpt="UVM_VCS_MACRO_OPT"
  globalMacroOpt="GLOBAL_VCS_MACOR_OPT"
  realCoreOpt="REAL_CORE_OPT"
  modules="modules"

class moduleStruct():
  name="name"
  commonMacroOpt="COMMON_VCS_MACRO_OPT"
  tests="tests"

class testStruct():
  module="module"
  stage1="stage1"
  stage2="stage2"
  smoke="smoke"
  full="full"
  codecoverage="codecoverage"
  iteration="iteration" 
  uvmTestName="UVM_TESTNAME"
  macroOpt="VCS_MACRO_OPT"
  plusArgs="VCS_PLUSARGS_OPT"

ymlJobFormat="\
{module} {index}/{total} [{case}]:\n\
  extends: template\n\
{stageFormat}\
{scheduleFormat}\
  script:\n\
    - ./uvm_case.sh {case} {option}\n\
  interruptible: {interruptible}\n\
  rules: \n\
    - !reference [.default_rules, rules]\n"

stageFormat="\
  stage: {stage}\n"
scheduleOnly="\
  stage: stage2\n\
  rules: \n\
    - !reference [.default_rules, rules]\n\
    - if: $CI_PIPELINE_SOURCE != \"schedule\"\n\
      when: never\n"
scheduleExcept="\
  rules: \n\
    - !reference [.default_rules, rules]\n\
    - if: $CI_PIPELINE_SOURCE == \"schedule\"\n\
      when: never\n"

modules=[]
uvmMacroOpt=""
globalMacroOpt=""

#compile_command="make"

def writeYml(module_file, f, name):
  with open(module_file,"r") as module_f:
    module=json.load(module_f)
  module_f.close()
  tests = module[moduleStruct.tests]
  stage1_index = 0
  stage2_index = 0
  schedule_index = 0
  stage1_total = 0
  stage2_total = 0
  schedule_total = 0
  for key in tests:
    if "#" in key:
      continue
    if "gate_only" in tests[key]:
      if tests[key]["gate_only"] == "true":
        continue
    if tests[key][testStruct.stage1] == "true":
      stage1_total += 1
    elif tests[key][testStruct.stage2] == "true":
      stage2_total += 1
    else:
      schedule_total += 1
    
  for key in tests:
    if "#" in key:
      continue
    if "gate_only" in tests[key]:
      if tests[key]["gate_only"] == "true":
        continue
    case=key
    option=""
    if tests[key][testStruct.stage1] == "true":
      stage1_index += 1
      stage=stageFormat.format(stage=testStruct.stage1)
      schedule=scheduleExcept
      interruptible = "true"
      f.write(ymlJobFormat.format(module=name,case=case,index=stage1_index, total=stage1_total,stageFormat=stage,scheduleFormat=schedule,option=option,interruptible=interruptible))
    elif tests[key][testStruct.stage2] == "true":
      stage2_index += 1
      stage=stageFormat.format(stage=testStruct.stage2)
      schedule=""
      interruptible="true"
      f.write(ymlJobFormat.format(module=name,case=case,index=stage2_index, total=stage2_total,stageFormat=stage,scheduleFormat=schedule,option=option,interruptible=interruptible))
    else:
      schedule_index += 1
      stage=""
      schedule=scheduleOnly
      interruptible="false"
      f.write(ymlJobFormat.format(module=name,case=case,index=schedule_index, total=schedule_total,stageFormat=stage,scheduleFormat=schedule,option=option,interruptible=interruptible))
    f.write("\n")

def plusArgsOpt(name, test):
  """the plusargs of a case; a fault injection never comes from the case JSON, it would run in every regression"""
  if "+UVM_INJECT" in test[testStruct.plusArgs].replace(" ", ""):
    print("ERROR: "+name+": +UVM_INJECT in "+testStruct.plusArgs+" - give it on the command line of wsim_oeda only")
    exit(1)
  return "" if test[testStruct.plusArgs] == "" else " VCS_PLUSARGS_OPT="+test[testStruct.plusArgs]

def writeModule(module_file, regression_type,f,name,gls_mode):
  global uvmMacroOpt
  global globalMacroOpt
  macros=[]
  with open(module_file,"r") as module_f:
    module=json.load(module_f)
  module_f.close()
  if not name == module[moduleStruct.name]:
    print("ERROR: the name in "+module_file+" is not the same as "+name+". Please check "+module_file)
    exit(1)
  tests = module[moduleStruct.tests]
  
  for item in module[moduleStruct.commonMacroOpt].split("+"):
    macros.append(item)
  for key in tests:
    if "#" in key:
      continue

    if not regression_type == testStruct.module:
      if not (tests[key][regression_type] == "true"):
        continue

    #gate level simulation define
    netlist = ""
    if gls_mode:
      if not "gate_post_sim" in tests[key]:
        continue
      elif tests[key]["gate_post_sim"] != "true":
        continue

      if "core_netlist" in tests[key]:
        if tests[key]["core_netlist"] == "true":
          netlist = " core_netlist=1"
    else:
      if "gate_only" in tests[key]:
        if tests[key]["gate_only"] == "true":
          continue

    dpo_sub_name=""
    mudue_name="mudue_name="+module[moduleStruct.name]+" "
    testname="testname="+key+" "
    if (option.dpo_status != "learn"):
      iteration=" iter="+tests[key][testStruct.iteration]+" "
    else:
      iteration=" iter=1 "
    uvmtestname=" UVM_TESTNAME="+tests[key][testStruct.uvmTestName]
    testOpt=module
    vcsOpt = " VCS_MACRO_OPT=\'+define" + uvmMacroOpt + globalMacroOpt + module[moduleStruct.commonMacroOpt] + tests[key][testStruct.macroOpt] + "\'"
    if "exclude" in tests[key]:
      vcsOpt = vcsOpt.replace(tests[key]["exclude"], "")
    for item in tests[key][testStruct.macroOpt].split("+"):
      # print("tests: item", item,"macros:",macros)
      if not (item in macros):
        macros.append(item)
    if("DPO_SUB_NAME" in vcsOpt):
      dpo_sub_name=re.search("DPO_SUB_NAME.*=\w+",vcsOpt).group(0).split("=")[1]
      dpo_sub_name="dpo_sub_name=_"+dpo_sub_name+" "
    
    plusArgs=plusArgsOpt(key, tests[key])
    coverage=" cm=1" if tests[key][testStruct.codecoverage] == "true" else ""
    line=testname+iteration+mudue_name+dpo_sub_name+uvmtestname+coverage+vcsOpt+plusArgs+netlist
    #line=testname+iteration+mudue_name+dpo_sub_name+compile_command+uvmtestname+coverage+vcsOpt+plusArgs+netlist+block_level
    f.write(line)
    f.write("\n")

  f2 = open(name+"macros", "a+")
  for item in macros:
    f2.write(item+"\n")

def writeTest(mudue_name,testcase,moduleCommonOpt,f,name):
  global uvmMacroOpt
  global globalMacroOpt
  uvmtestname=" UVM_TESTNAME="+testcase[testStruct.uvmTestName]
  dpo_sub_name=""
  
  if (option.dpo_status != "learn"):
    iteration=" iter="+testcase[testStruct.iteration]+" "
  else:
    iteration=" iter=1 "
    
  vcsOpt = " VCS_MACRO_OPT=\'+define" + uvmMacroOpt + globalMacroOpt + moduleCommonOpt + testcase[testStruct.macroOpt] + "\'"
  if "exclude" in testcase:
    vcsOpt=vcsOpt.replace(testcase["exclude"],"")
  if("DPO_SUB_NAME" in vcsOpt):
    dpo_sub_name="_"+re.search("DPO_SUB_NAME.*=\w+",vcsOpt).group(0).split("=")[1]

  plusArgs=plusArgsOpt(name, testcase)
  coverage=" cm=1" if testcase[testStruct.codecoverage] == "true" else ""
  line="testname="+name+iteration+"mudue_name="+mudue_name+" dpo_sub_name="+dpo_sub_name+uvmtestname+coverage+vcsOpt+plusArgs
  #line="testname="+name+iteration+"mudue_name="+mudue_name+" dpo_sub_name="+dpo_sub_name+" make"+uvmtestname+coverage+vcsOpt+plusArgs
  f.write(line)
  f.write("\n")

if __name__=="__main__":
  ## initialize the Optionparser
  usage="%prog [options] arg1 arg2\nPlease check -h for usage\n"
  parser=OptionParser(usage=usage)
  ## parse whether there is a given input json file
  parser.add_option('-f',action='store',type="string",dest="filename",help="put the target json file")
  ## parse whether there is a chip_define file
  parser.add_option('--define',action='store',type="string",dest="chip_define",help="put chip_define.sv file")
  ## parse whether single case to be executed
  parser.add_option('-c',action='store',type="string",dest="testcase",help="put the testcase you want to running, or several: a,b,c")
  ## parse whether command want to run in module-wise
  parser.add_option('-m',action='store',type="string",dest="module",help="btc module, including "+str(modules))
  ## parse whether command want to have a specific output path
  parser.add_option('-o',action='store',type="string",dest="output", help="write output to specified file")
  ## parse whether command want to run with real core
  parser.add_option('--real',action='store_true',dest="realcore", help="define macro to run real core")
  ## parse whether command wants to run in smoke stage1
  parser.add_option('--stage1', action='store_true',dest="smoke_stage1", help="find out all tests that expected to run in smoke stage1")
  ## parse whether command wants to run in smoke stage2
  parser.add_option('--stage2', action='store_true',dest="smoke_stage2", help="find out all tests that expected to run in smoke stage2")
  ## parse whether command wants to run in smoke
  parser.add_option('--smoke', action='store_true', dest="smoke", help="find out all tests that expected to run in smoke")
  ## parse whether command wants to run in full regression
  parser.add_option('--full', action='store_true', dest="full", help="find out all tests that expected to run full regression")
  ## parse whether command wants to run with level
  parser.add_option('-l', action='store', type="string", dest="level", help="decide whether need to run in gate/post level simulation")
  ## dpo status
  parser.add_option('--dpo', action='store', type="string", dest="dpo_status", help="decide what dpo status is")
  option, args = parser.parse_args(sys.argv)

  if (option.filename is not None):
    filename=option.filename
  filepath=os.path.dirname(os.path.realpath(filename))+"/"
  print("filepath:",filepath)
  # print("filename:",filename)

  with open(filename,'r') as load_f:
    load_dict = json.load(load_f)
  load_f.close()
  # UVM_REG_DATA_WIDTH / UVM_HDL_MAX_WIDTH are derived from the register table:
  # gen_reg_model.py writes <verify>/ral/ral_reg_width (widest register, bits).
  # UVM library default is 64; the derived value wins when it exceeds that.
  uvm_data_width=64
  ral_width_file=os.path.join(os.path.dirname(os.path.realpath(filename)),"..","ral","ral_reg_width")
  if os.path.isfile(ral_width_file):
    try:
      uvm_data_width=max(uvm_data_width,int(open(ral_width_file).read().strip()))
    except ValueError:
      print("warn: bad ral_reg_width content, UVM_REG_DATA_WIDTH stays 64")
  else:
    print("warn: ral_reg_width not found, UVM_REG_DATA_WIDTH defaults to 64")
  uvmMacroOpt=load_dict[JsonHighLevelStruct.uvmMacroOpt]+"+UVM_REG_DATA_WIDTH="+str(uvm_data_width)+"+UVM_HDL_MAX_WIDTH="+str(uvm_data_width)
  #print(uvmMacroOpt)
  globalMacroOpt=load_dict[JsonHighLevelStruct.globalMacroOpt]
  if option.realcore :
    globalMacroOpt+=load_dict[JsonHighLevelStruct.realCoreOpt]
  modules = load_dict[JsonHighLevelStruct.modules]
  #print("modules:",modules)

  GLS_mode = False
  if (option.level == "gate" or option.level == "post"):
    GLS_mode = True
  print("GLS_mode:",GLS_mode)

  singleTestMode=False
  if (option.testcase is not None):
    singleTestMode=True
    testcases=[]                 # -c a,b,c: each case once, in the given order
    for c in option.testcase.split(","):
      if c.strip() and not c.strip() in testcases:
        testcases.append(c.strip())
    foundcases={}

  FullMode=True
  #print("option.module is: ",option.module)
  if (option.module is not None):
    if not option.module in modules:
      print("ERROR: from "+__file__+" please check the module name to be correct or not.")
      print("current available module are ", modules)
      exit(1)
    FullMode=False
    targetmodule=option.module

  output="./fullUvmTest.list"
  if option.output is not None:
    output=option.output
  f = open(output,"a+")

  
## decide which regression set want to run, default will be smoke
  regression_type=testStruct.module
  if option.smoke_stage1:
    regression_type=testStruct.stage1
  elif option.smoke_stage2:
    regression_type=testStruct.stage2
  elif option.smoke:
    regression_type=testStruct.smoke
  elif option.full:
    regression_type=testStruct.full

  if not FullMode:
    #single module regression
    if targetmodule in modules:
      f.write("//"+targetmodule+"\n")
      print("current regression module:",modules[targetmodule])
      module_file=filepath+modules[targetmodule]
      writeModule(module_file, regression_type, f, targetmodule,GLS_mode)

  else:
    for key in modules:
      if "#" in key:
        continue
      module_file=filepath+modules[key]
      if singleTestMode:
        with open(module_file,"r") as module_f:
          print("module file open is:"+module_file)
          module=json.load(module_f)
        module_f.close()
        if not key == module[moduleStruct.name]:
          print("ERROR: the "+module[moduleStruct.name]+" in "+module_file+" is not the same as "+key+". Please check "+module_file)
          exit(1)
        mudue_name=module[moduleStruct.name]
        for testcase in testcases:
          if testcase in module[moduleStruct.tests] and not testcase in foundcases:
            foundcases[testcase]=(mudue_name,module[moduleStruct.tests][testcase],module[moduleStruct.commonMacroOpt])
        if len(foundcases) == len(testcases):
          break
      else:
        #all module regression
        f.write("//"+key+"\n")
        writeModule(module_file, regression_type, f, key, GLS_mode)

    if singleTestMode:
      missing=[c for c in testcases if not c in foundcases]
      if missing or not testcases:
        print("ERROR: from file (" + __file__ + ") " + (", ".join(missing) or "an empty case name") + " is not in the test.json file")
        exit(1)
      for testcase in testcases:
        mudue_name,entry,commonOpt=foundcases[testcase]
        f.write("//"+testcase+"\n")
        writeTest(mudue_name,entry,commonOpt,f,testcase)
  f.close()


  ##yml generation
  # output=os.path.dirname(os.path.abspath(__file__))+"/.gitlab-ci-case.yml"
  # f_yml = open(output, "w")
  # f_yml.write("include:\n")
  # for key in modules:
  #   if "#" in key:
  #     continue
  #   f_yml.write(" - 'verify/uvm/test/.gitlab-ci-case-"+key+".yml'\n")
  #   module_file=filepath+modules[key]
  #   module_yml=open(os.path.dirname(os.path.abspath(__file__))+"/.gitlab-ci-case-"+key+".yml","w")
  #   writeYml(module_file, module_yml, key)
  #   module_yml.close()
  # f_yml.close()