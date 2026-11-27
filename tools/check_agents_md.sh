#!/usr/bin/env bash
# Checks the agent-facing documentation. Runs on the host, without Docker; `./run check` calls it.
#   1. Line caps: root AGENTS.md 200; any other AGENTS.md and docs/rules/*.md 150.
#   2. Every relative Markdown link resolves to an existing file or folder.
#   3. Every open plan opens with its **Estado:** line.
#   4. No CLAUDE.md anywhere: it would shadow every AGENTS.md.
# Adapted from the frontend repository's check of the same name.
set -euo pipefail

cd "$(dirname "$0")/.."

ROOT_CAP=200
OTHER_CAP=150
STATUS_WITHIN=5
failed=0

section_failed=0

fail() {
  echo "FAIL  $*"
  failed=1
  section_failed=1
}

# Closes a section: one quiet line when nothing in it failed.
summary() {
  if ((section_failed == 0)); then
    echo "ok    $*"
  fi
  section_failed=0
}

# Every file that is tracked, or untracked and not ignored, and still exists on disk.
repo_files() {
  git ls-files -z --cached --others --exclude-standard -- "$@" |
    while IFS= read -r -d '' file; do
      [[ -e "$file" ]] && printf '%s\0' "$file"
    done
}

# --- 1. Line caps ----------------------------------------------------------------------------
caps=0
while IFS= read -r -d '' file; do
  case "$file" in
    AGENTS.md) cap=$ROOT_CAP ;;
    */AGENTS.md | docs/rules/*.md) cap=$OTHER_CAP ;;
    *) continue ;;
  esac
  lines=$(wc -l <"$file")
  caps=$((caps + 1))
  if ((lines > cap)); then
    fail "$file: $lines lines, cap is $cap"
  fi
done < <(repo_files '*.md')
summary "line caps: $caps files checked"

# --- 2. Relative links -----------------------------------------------------------------------
links=0
while IFS= read -r -d '' file; do
  dir=$(dirname "$file")
  # awk drops fenced code blocks and prints one "line<TAB>target" per inline link.
  while IFS=$'\t' read -r line target; do
    [[ -n "$target" ]] || continue
    # A title after the path: [text](path "title").
    target="${target%% \"*}"
    # <path with spaces> wrapper.
    if [[ "$target" == \<*\> ]]; then
      target="${target#<}"
      target="${target%>}"
      # <enlace> with no slash and no dot is a template placeholder, not a wrapped path.
      [[ "$target" == */* || "$target" == *.* ]] || continue
    fi
    case "$target" in
      http://* | https://* | mailto:* | \#*) continue ;;
      *\<* | *...* | *…*) continue ;; # template placeholders
    esac
    target="${target%%#*}"
    [[ -n "$target" ]] || continue
    links=$((links + 1))
    if [[ "$target" == /* ]]; then
      resolved=".$target"
    else
      resolved="$dir/$target"
    fi
    if [[ ! -e "$resolved" ]]; then
      fail "$file:$line: broken link ($target)"
    fi
  done < <(
    awk '
      /^[[:space:]]*(```|~~~)/ { fenced = !fenced; next }
      fenced { next }
      {
        text = $0
        gsub(/`[^`]*`/, "", text) # inline code is not a link
        while (match(text, /\]\([^)]*\)/)) {
          print NR "\t" substr(text, RSTART + 2, RLENGTH - 3)
          text = substr(text, RSTART + RLENGTH)
        }
      }
    ' "$file"
  )
done < <(repo_files '*.md')
summary "links: $links relative links checked"

# --- 3. Status line of open plans ----------------------------------------------
stateful=0
while IFS= read -r -d '' file; do
  case "$file" in
    docs/plans/_plantilla.md | */archive/*) continue ;;
    docs/plans/*.md) [[ "${file#docs/plans/}" != */* ]] || continue ;;
    *) continue ;;
  esac
  stateful=$((stateful + 1))
  if ! head -n "$STATUS_WITHIN" "$file" | grep -q '^\*\*Estado:\*\*'; then
    fail "$file: no '**Estado:**' line in its first $STATUS_WITHIN lines"
  fi
done < <(repo_files 'docs/plans')
summary "status lines: $stateful open plans checked"

# --- 4. No CLAUDE.md -------------------------------------------------------------------------
while IFS= read -r -d '' file; do
  fail "$file: CLAUDE.md is not allowed here, it would shadow every AGENTS.md"
done < <(
  find . \( -name .venv -o -name .git -o -name storage \) -prune -o \
    -type f \( -name CLAUDE.md -o -name CLAUDE.local.md \) -print0
)

if ((failed)); then
  echo "check_agents_md: FAILED"
  exit 1
fi
echo "check_agents_md: all checks passed"
