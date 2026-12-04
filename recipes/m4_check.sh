python3 photo_edit.py Work/renders/m4_key_spec.json | tail -2; F=/Users/mymac/Apps/ffmpeg/ffmpeg; V=$(ls Review/*/M4_Unlocked.mp4 | tail -1)
$F -y -v error -i $V -vf "fps=4,scale=150:-2,tile=13x6" -frames:v 1 Work/renders/m4_tile.jpg
$F -y -v error -ss 1.9 -t 0.5 -i $V -vf "fps=30,scale=150:-2,tile=13x2" -frames:v 1 Work/renders/m4_t1.jpg
$F -y -v error -ss 4.88 -t 0.45 -i $V -vf "fps=30,scale=150:-2,tile=13x1" -frames:v 1 Work/renders/m4_t2.jpg
$F -y -v error -i Work/renders/m4_tile.jpg -i Work/renders/m4_t1.jpg -i Work/renders/m4_t2.jpg -filter_complex vstack=inputs=3 Work/renders/m4_check.jpg
$F -y -v error -i $V -vf "scale=720:-2" -crf 23 -c:a copy -movflags +faststart Work/renders/M4_Unlocked_phone.mp4
python3 - <<'E'
from hype_edit import decode_audio; import numpy as np,glob
y,sr=decode_audio(sorted(glob.glob("Review/*/M4_Unlocked.mp4"))[-1],0,20);k=sr//10
print([int(20*np.log10(y[i:i+k].std()+1e-5)) for i in range(0,len(y)-k,k)])
E
