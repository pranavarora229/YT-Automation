# 140 bpm, beat 0.42857s. Lights OUT whenever the music goes silent: beats 0-6, 8-12, 16-17, 24-28, 32-33, 40-42
# shots first: python3 ramp.py Work/renders/garage86_ramp.json
X=Work/audio/fx; E=Work/audio/sfx
python3 fx_mix.py Work/renders/garage86_fx.wav 18.0 \
 "$X/light_556765.mp3@0.857:vol=0.30:dur=0.5:fade=0.2" "$X/light_556765.mp3@1.714:vol=0.35:dur=0.6:fade=0.2" "$X/light_556765.mp3@2.143:vol=0.4:dur=0.5:fade=0.2" \
 "$X/riser_840719.mp3@2.50:vol=0.25:fade=0.05" "$X/boom_648614.mp3@2.58:vol=0.5" \
 "$E/339703.mp3@2.60:mode=start:vol=0.30:dur=0.85:fade=0.1" \
 "$X/light_395378.mp3@3.43:mode=start:vol=0.40:dur=1.6:fade=0.5" "$X/light_556765.mp3@4.72:vol=0.3:dur=0.5:fade=0.15" \
 "$X/boom_649445.mp3@5.15:vol=0.45" "$X/light_395378.mp3@6.86:mode=start:vol=0.3:dur=0.42:fade=0.1" \
 "$X/whoosh_706679.mp3@7.29:vol=0.3" "$X/whoosh_743004.mp3@7.71:vol=0.25" "$X/whoosh_706679.mp3@8.14:vol=0.28" "$X/whoosh_743004.mp3@8.57:vol=0.28" "$X/whoosh_706679.mp3@9.43:vol=0.28" \
 "$X/light_635642.mp3@10.29:mode=start:vol=0.40:dur=1.6:fade=0.4" "$X/light_556765.mp3@11.6:vol=0.3:dur=0.5:fade=0.15" \
 "$X/whoosh_351256.mp3@12.1:vol=0.4:fade=0.3" "$X/boom_648614.mp3@12.0:vol=0.5" "$E/113179.mp3@12.05:mode=start:vol=0.28:from=8:dur=1.65:fade=0.1" \
 "$X/light_395378.mp3@13.71:mode=start:vol=0.3:dur=0.42:fade=0.1" \
 "$X/whoosh_706679.mp3@14.14:vol=0.3" "$X/whoosh_743004.mp3@14.57:vol=0.25" "$X/whoosh_706679.mp3@15.0:vol=0.28" \
 "$E/339703.mp3@15.43:mode=start:vol=0.28:from=4:dur=1.7:fade=0.1" "$X/light_395378.mp3@17.14:mode=start:vol=0.4:dur=0.85:fade=0.3"
python3 hype_edit.py --title "Lights Out 86" --music 703568 --drop-at 13.745 --bpm 140 --grade none --sfx none --fx-track Work/renders/garage86_fx.wav --fade-out 0.3 --shots \
 "ga01@0:b=6" "ga02@0:b=2:fx=punch" "ga03@0:b=4" "ga04@0:b=4:fx=punch" "ga05@0:b=1" "ga06@0:b=1" "ga07@0:b=1" "ga08@0:b=1" "ga09@0:b=2" "ga10@0:b=2" \
 "ga11@0:b=4" "ga12@0:b=4:fx=punch" "ga13@0:b=1" "ga14@0:b=1" "ga15@0:b=1" "ga16@0:b=1" "ga17@0:b=4" "ga18@0:b=2"
