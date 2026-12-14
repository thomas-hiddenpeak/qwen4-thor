set -eu
d="$(dirname "$0")"
for version in before after; do
  args=()
  if test "$version" = before;then args=(-I"$d/old");fi
  g++-14 -std=c++23 -Wall -Wextra -Werror -O2 -pthread "${args[@]}" -Iinclude "$d/interleave.cpp" src/runtime/system_memory.cpp -o "$d/$version-pressure"
done
sudo -n /usr/bin/python3 -IB "$d/kernel.py"
