bash Work/renders/t50_build.sh | tail -2; D=Review/2026-12-03; mv -f Review/T50_Ignition.mp4 $D/; F=/Users/mymac/Apps/ffmpeg/ffmpeg
$F -y -v error -i $D/T50_Ignition.mp4 -vf "fps=4,scale=150:-2,tile=12x5" -frames:v 1 Work/renders/t50_a.jpg
$F -y -v error -ss 2.7 -t 0.6 -i $D/T50_Ignition.mp4 -vf "fps=20,scale=150:-2,tile=12x1" -frames:v 1 Work/renders/t50_b.jpg
$F -y -v error -i Work/renders/t50_a.jpg -i Work/renders/t50_b.jpg -filter_complex vstack Work/renders/t50_check.jpg
$F -y -v error -i $D/T50_Ignition.mp4 -vf scale=720:-2 -crf 20 -c:a copy -movflags +faststart Work/renders/T50_Ignition_phone.mp4
