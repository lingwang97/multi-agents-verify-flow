#!/usr/bin/env bash
################################################################################
# file_manage.sh - deploy flow files from script/ into their runtime locations.
# Runs on Linux (bash).
# Safe to run from any working directory; paths are resolved relative to this
# script so `bash script/file_manage.sh` and `./file_manage.sh` both work.
################################################################################

set -euo pipefail

# Resolve the directory this script lives in (verify/script), portably.
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
root_dir="$(cd "$script_dir/.." && pwd)"   # verify/

# copy <src> <dst>: ensure the destination's parent dir exists, then copy.
# Dir -> existing dir syncs CONTENTS (cp -R src/. dst/); plain `cp -R src dst`
# would re-nest the tree (utils/utils/) and never refresh existing files.
# -p keeps the source mtimes: the RAL regeneration check of wsim and wsim_oeda
# compares the mtime of utils/reg/gen_reg_model.py with the generated model, so a
# deploy must not make an unchanged script look newer (forced RalGen run). The
# wsim_oeda build key hashes source contents and does not depend on mtimes.
copy() {
    src="$1"
    dst="$2"
    if [ ! -e "$src" ]; then
        echo "ERROR: source not found: $src" >&2
        exit 1
    fi
    mkdir -p "$(dirname "$dst")"
    if [ -d "$src" ] && [ -d "$dst" ]; then
        cp -Rp "$src"/. "$dst"/
    else
        cp -Rp "$src" "$dst"
    fi
    echo "  $src -> $dst"
}

echo "Deploying flow files (root: $root_dir)"
copy "$script_dir/utils"                  "$root_dir/utils"
copy "$script_dir/sflow/wsim"             "$root_dir/../sim/wsim"
copy "$script_dir/sflow/wsim_oeda"        "$root_dir/../sim/wsim_oeda"
chmod +x "$root_dir/../sim/wsim" "$root_dir/../sim/wsim_oeda"
copy "$script_dir/sflow/project_name"     "$root_dir/../sim/project_name"
copy "$script_dir/sflow/testjson2lst.py"  "$root_dir/tb_top/scripts/testjson2lst.py"
copy "$script_dir/sflow/Makefile"         "$root_dir/tb_top/scripts/Makefile"
copy "$script_dir/sflow/Makefile.rtdbg.tcl" "$root_dir/tb_top/scripts/Makefile.rtdbg.tcl"
copy "$script_dir/sflow/Makefile.run.tcl"   "$root_dir/tb_top/scripts/Makefile.run.tcl"
echo "Done."
