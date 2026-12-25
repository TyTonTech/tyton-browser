#!/bin/bash
# make-films.sh <folder>: short films for check-on-pc.py's part "films", like those of a media server at home.
# Every picture carries its number, as 12 black or white fields along its upper edge (the first one counts 1,
# the next one 2, and so on), so that a page can tell whether all of them arrive, and in the right order.
set -e
mkdir -p "$1"
into=$1
make() { local name=$1 size=$2; shift 2
  local height=$((${size%x*} / 24))
  ffmpeg -v error -y -f lavfi -i "testsrc2=s=$size:r=24:d=12" -f lavfi -i "sine=frequency=300:duration=12" \
    -filter_complex "[0]split[film][copy];[copy]crop=12:2:0:0,format=gray,geq=lum='if(bitand(N,pow(2,X)),235,16)',scale=${size%x*}:$height:flags=neighbor[number];
                     [film][number]overlay=0:0:format=auto[picture]" -map "[picture]" -map 1:a \
    -c:a aac -b:a 96k -g 48 -bf 3 "$@" "$into/$name"
}
pieces=(-movflags frag_keyframe+empty_moov+default_base_moof)
make h264-1080p.mp4 1920x1080 -c:v libx264 -preset fast -crf 26 -pix_fmt yuv420p "${pieces[@]}"
make hevc-1080p.mkv 1920x1080 -c:v libx265 -preset fast -crf 28 -pix_fmt yuv420p -x265-params log-level=error
make hevc-10bit-1080p.mp4 1920x1080 -c:v libx265 -preset fast -crf 28 -pix_fmt yuv420p10le -tag:v hvc1 -x265-params log-level=error "${pieces[@]}"
make hevc-10bit-2160p.mp4 3840x2160 -c:v libx265 -preset superfast -crf 30 -pix_fmt yuv420p10le -tag:v hvc1 -x265-params log-level=error "${pieces[@]}"
make av1-10bit-2160p.mp4 3840x2160 -c:v libsvtav1 -preset 10 -crf 38 -pix_fmt yuv420p10le "${pieces[@]}"
# HDR as on films and YouTube (HDR10). Test pictures have no real HDR colors; these only say that they are HDR.
hdr=(-color_primaries bt2020 -color_trc smpte2084 -colorspace bt2020nc -pix_fmt yuv420p10le)
make hevc-hdr-2160p.mp4 3840x2160 -c:v libx265 -preset superfast -crf 30 "${hdr[@]}" -tag:v hvc1 -x265-params log-level=error:hdr10=1:repeat-headers=1:max-cll=1000,400 "${pieces[@]}"
make av1-hdr-2160p.mp4 3840x2160 -c:v libsvtav1 -preset 10 -crf 38 "${hdr[@]}" "${pieces[@]}"
ls -l "$into"
