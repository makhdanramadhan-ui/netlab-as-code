#!/usr/bin/env bash
set -euo pipefail

CAST_PATH="${1:?Usage: record_terminal_clip.sh <cast_path> <mp4_path> <script_cmd>}"
MP4_PATH="${2:?Usage: record_terminal_clip.sh <cast_path> <mp4_path> <script_cmd>}"
SCRIPT_CMD="${3:?Usage: record_terminal_clip.sh <cast_path> <mp4_path> <script_cmd>}"

mkdir -p "$(dirname "$CAST_PATH")" "$(dirname "$MP4_PATH")"
GIF_PATH="${CAST_PATH%.cast}.gif"

asciinema rec \
  --quiet \
  --overwrite \
  --cols 110 \
  --rows 32 \
  -c "$SCRIPT_CMD" \
  "$CAST_PATH"

agg --cols 110 --rows 32 --font-size 22 "$CAST_PATH" "$GIF_PATH"

ffmpeg -y -i "$GIF_PATH" \
  -movflags faststart \
  -pix_fmt yuv420p \
  -vf "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=#121314" \
  -c:v libx264 \
  -crf 16 \
  "$MP4_PATH"

rm -f "$GIF_PATH"
