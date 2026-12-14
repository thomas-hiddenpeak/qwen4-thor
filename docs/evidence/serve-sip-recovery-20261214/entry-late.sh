set -eu
stage=$(realpath "$(dirname "$0")")
test ! -e "$stage/tmp/absent-policy"
export CUDA_VISIBLE_DEVICES=''
exec timeout -k 2 16 gdb -q -nx --batch -iex 'set debuginfod enabled off' -ex 'set pagination off' -ex 'run' -ex 'bt 8' --args "$1" serve --model-dir "$stage/tmp/absent-model" --file-input-policy-file "$stage/tmp/absent-policy" --object-store-dir "$stage/tmp/no-store"
