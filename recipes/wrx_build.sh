X=Work/audio/fx
# beat 0.438s: drop 2.628, hills from 6.131 every 2 beats, fast cuts 9.635.., orbit back 11.387, last shot 13.139, end 15.766
python3 fx_mix.py Work/renders/wrx_fx.wav 15.77 \
 "$X/rain_380651.mp3@0:mode=start:vol=0.16:dur=2.75:fade=0.3" "$X/foghorn_181949.mp3@0.5:vol=0.30:mode=start:dur=2.2:fade=0.8" \
 "$X/riser_840719.mp3@2.55:vol=0.28:fade=0.05" "$X/whoosh_706679.mp3@2.40:vol=0.5" "$X/boom_648614.mp3@2.63:vol=0.6" \
 "Work/audio/sfx/478756.mp3@2.75:mode=start:vol=0.38:dur=3.2:fade=0.8" \
 "$X/whoosh_706679.mp3@6.13:vol=0.28" "$X/whoosh_743004.mp3@7.01:vol=0.25" "$X/whoosh_706679.mp3@7.88:vol=0.28" "$X/whoosh_743004.mp3@8.76:vol=0.25" \
 "$X/whoosh_706679.mp3@9.64:vol=0.3" "$X/whoosh_706679.mp3@10.51:vol=0.3" "$X/boom_648729.mp3@11.39:vol=0.4" \
 "Work/audio/sfx/478756.mp3@13.14:mode=start:vol=0.35:from=5:dur=2.6:fade=0.8"
python3 hype_edit.py --title "Harbor STI" --music 787545 --drop-at 14.02 --bpm 137 --grade storm --sfx none --fx-track Work/renders/wrx_fx.wav --fade-out 0.6 --shots \
 "wr01@0:b=6" "wr02@0:b=8:fx=punch" "wr03@0:b=2" "wr04@0:b=2" "wr05@0:b=2" "wr06@0:b=2" "wr07@0:b=1" "wr08@0:b=1" "wr09@0:b=1" "wr10@0:b=1" "wr11@0:b=4:fx=punch" "wr12@0:b=6"
