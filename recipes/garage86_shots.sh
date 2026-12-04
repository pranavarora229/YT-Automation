r(){ python3 ramp.py Work/renders/garage86_ramp.json --only "$@"; }
r ga01 ga02 ga06 ga07 ga08 ga13 & r ga03 ga05 ga09 ga10 ga11 ga15 & r ga04 ga12 ga14 ga16 ga17 ga18 & wait
