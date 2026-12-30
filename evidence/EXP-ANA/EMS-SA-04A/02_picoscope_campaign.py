#!/usr/bin/env python3
"""Interactive EM-Sense passive acquisition; one PicoScope session per campaign."""
import argparse
import csv
import ctypes as C
import hashlib
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROFILES = {"long": (127, 2_000_000), "fast": (4, 625_000)}
CONDITIONS = [
    ("REF", "Reference check", "Punta PVP2350 en la salida de compensacion (1 kHz, 3 Vpp nominales); pinza en carcasa BNC; Arduino desconectado del scope."),
    ("SHORT", "Instrument short", "Punta y pinza PVP2350 unidas directamente entre si; sin contacto con Arduino."),
    ("A", "No EM probe", "Arduino adquiriendo con firmware original; sonda EM desconectada de A0; resistencia de 1 MOhm conservada; Pi desconectada; PVP2350 punta A0, pinza GND."),
    ("B", "EM probe far", "Arduino adquiriendo; sonda EM conectada y alejada de Pi desconectada; PVP2350 punta A0, pinza GND; documentar distancia y orientacion."),
    ("C", "Pi off", "Arduino adquiriendo; sonda EM en posicion habitual fija; Pi apagada y desconectada de alimentacion; PVP2350 punta A0, pinza GND."),
    ("D", "Pi idle", "Misma posicion de sonda EM; Pi encendida y en reposo documentado; Arduino adquiriendo; PVP2350 punta A0, pinza GND."),
    ("E", "Pi load", "Misma posicion de sonda EM; Pi con carga legitima fija y documentada; Arduino adquiriendo; PVP2350 punta A0, pinza GND."),
]
RANGES = {"100mV": (0.1, "100MV"), "200mV": (0.2,"200MV"),
          "500mV": (0.5,"500MV"), "1V": (1.0,"1V")}

def now():
    return datetime.now(timezone.utc).isoformat()

def sha(p):
    h = hashlib.sha256()
    with open(p,"rb") as f:
        for chunk in iter(lambda: f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def write_json(p, obj):
    tmp = p.with_suffix(p.suffix+".tmp")
    tmp.write_text(json.dumps(obj,indent=2,allow_nan=False)+"\n")
    tmp.replace(p)

def manifest(p):
    items = sorted(q for q in p.rglob("*")
                   if q.is_file() and q != p/"manifest.sha256")
    with (p/"manifest.sha256").open("w") as f:
        for q in items:
            f.write(sha(q)+"  "+str(q.relative_to(p))+"\n")

def write_csv(p,rows):
    if not rows:
        return
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with p.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields)
        w.writeheader(); w.writerows(rows)

def ask(prompt):
    return input(prompt).strip()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--range",choices=RANGES,default="1V")
    parser.add_argument("--repetitions",type=int,choices=range(1,11),default=3)
    parser.add_argument("--confirm-x10",action="store_true",required=True)
    opt=parser.parse_args()
    import numpy as np
    from picosdk.ps5000a import ps5000a as ps
    from picosdk.functions import assert_pico_ok

    out=opt.output
    out.mkdir(parents=True,exist_ok=False)
    amp,key=RANGES[opt.range]
    h=C.c_int16()
    opened=False
    errors=[]
    ledger=[]
    close_results={}
    meta=dict(status="INCOMPLETE",started_utc=now(),python=sys.version,
              platform=platform.platform(),numpy=np.__version__,synthetic_data=False,
              instrument={},script_sha256=sha(Path(__file__)),
              channel="A",coupling="DC",resolution_bits=16,
              probe_model="PVP2350",probe_attenuation=10,
              bnc_range_V=amp,nominal_tip_range_V=10*amp,
              trigger="disabled",downsampling="none",
              requested_repetitions=opt.repetitions,
              design="One instrument session; operator re-established setup repetitions (not independent sessions); short technical blocks only. Original Arduino data collected separately.",
              limitations="Nominal scope/probe scaling; loading and ground coupling possible; no hardware calibration, synchronization or anti-aliasing validation.",
              required_conditions=[c[0] for c in CONDITIONS])
    write_json(out/"campaign.json",meta)

    def checkpoint():
        meta.update(ledger=ledger,errors=errors,close_results=close_results)
        write_json(out/"campaign.json",meta)

    def capture(rep_out, cond, rep, profile, attempt, notes):
        tb,n=PROFILES[profile]
        dt_ns=C.c_float(); capacity=C.c_int32()
        assert_pico_ok(ps.ps5000aGetTimebase2(h,tb,n,C.byref(dt_ns),C.byref(capacity),0))
        if capacity.value<n or dt_ns.value<=0:
            raise RuntimeError("Unavailable timebase or sample capacity")
        dt=dt_ns.value*1e-9
        raw=(C.c_int16*n)(); dummy=(C.c_int16*n)()
        start=now()
        assert_pico_ok(ps.ps5000aRunBlock(h,0,n,tb,None,0,None,None))
        try:
            ready=C.c_int16()
            deadline=time.monotonic()+max(30,n*dt+20)
            while not ready.value:
                assert_pico_ok(ps.ps5000aIsReady(h,C.byref(ready)))
                if time.monotonic()>deadline:
                    raise TimeoutError("Block capture timed out")
                time.sleep(.005)
            assert_pico_ok(ps.ps5000aSetDataBuffers(h,channel,C.byref(raw),C.byref(dummy),n,0,0))
            count=C.c_int32(n); overflow=C.c_int16()
            assert_pico_ok(ps.ps5000aGetValues(h,0,C.byref(count),1,0,0,C.byref(overflow)))
            if not 0<count.value<=n:
                raise RuntimeError("Invalid sample count")
            adc=np.ctypeslib.as_array(raw)[:count.value].copy()
            stop_time=now()
        finally:
            assert_pico_ok(ps.ps5000aStop(h))
        filename=profile+".npz"
        np.savez_compressed(rep_out/filename,adc=adc,sample_interval_s=np.float64(dt),volts_per_count=np.float64(scale))
        v=adc.astype(np.float64)*scale
        q01,q99=np.percentile(v,[1,99])
        clipped=bool(overflow.value or np.any(np.abs(adc.astype(np.int32))>=maximum.value))
        row=dict(condition=cond,repetition=rep,attempt=attempt,profile=profile,
                 file=filename,started_utc=start,finished_utc=stop_time,notes=notes,
                 timebase=tb,requested_samples=n,samples=len(v),dt_ns=float(dt_ns.value),
                 sample_rate_hz=1/dt,span_s=(len(v)-1)*dt,
                 bnc_range_V=amp,adc_max=maximum.value,volts_per_count=scale,
                 overflow_mask=overflow.value,clipping=clipped,record_complete=len(v)==n,
                 min_V=float(v.min()),max_V=float(v.max()),mean_V=float(v.mean()),
                 peak_to_peak_V=float(np.ptp(v)),p99_minus_p01_V=float(q99-q01),
                 ac_rms_V=float(v.std()),rms_V=float(np.sqrt(np.mean(v*v))))
        if profile=="long" and len(v)>1:
            t=np.fft.rfftfreq(len(v),dt)
            win=np.hanning(len(v))
            power=np.abs(np.fft.rfft((v-v.mean())*win))
            for low,high,label in [(45,55,"45_55"),(10,500,"10_500"),(900,1100,"900_1100"),(10,5000,"10_5000")]:
                idx=np.flatnonzero((t>=low)&(t<=high))
                if len(idx) and power[idx].max()>0:
                    i=idx[np.argmax(power[idx])]
                    row["peak_"+label+"_hz"]=float(t[i])
                    row["peak_"+label+"_amplitude_V"]=float(2*power[i]/win.sum())
            row["frequency_grid_step_hz"]=float(1/(len(v)*dt))
        print("{} R{:02d} {}: fs={:.3f} Hz Vpp={:.6f} V, AC_RMS={:.6f} V, clipping={}".format(
            cond,rep,profile,row["sample_rate_hz"],row["peak_to_peak_V"],row["ac_rms_V"],clipped),flush=True)
        if profile=="long":
            print("  Peak 45-55 Hz:",row.get("peak_45_55_hz"),"| Peak 900-1100 Hz:",row.get("peak_900_1100_hz"),flush=True)
        return row

    aborted=False
    try:
        s=ps.ps5000aOpenUnit(C.byref(h),None,ps.PS5000A_DEVICE_RESOLUTION["PS5000A_DR_16BIT"])
        if s in (282,286):
            opened=True
            s=ps.ps5000aChangePowerSource(h,s)
        assert_pico_ok(s); opened=True
        for index,name in [(0,"driver"),(3,"model"),(4,"serial")]:
            buf=C.create_string_buffer(256); needed=C.c_int16()
            assert_pico_ok(ps.ps5000aGetUnitInfo(h,buf,len(buf),C.byref(needed),index))
            meta["instrument"][name]=buf.value.decode(errors="replace").strip()
        if meta["instrument"]["model"]!="5443D" or meta["instrument"]["serial"]!="KP399/0070":
            raise RuntimeError("Unexpected instrument: "+str(meta["instrument"]))
        maximum=C.c_int16()
        assert_pico_ok(ps.ps5000aMaximumValue(h,C.byref(maximum)))
        if maximum.value<=0:
            raise RuntimeError("Invalid ADC scale")
        scale=10*amp/maximum.value
        meta.update(adc_max=maximum.value,nominal_tip_volts_per_count=scale)
        channel=ps.PS5000A_CHANNEL["PS5000A_CHANNEL_A"]
        dc=ps.PS5000A_COUPLING["PS5000A_DC"]
        rng=ps.PS5000A_RANGE["PS5000A_"+key]
        for ch in "BCD":
            assert_pico_ok(ps.ps5000aSetChannel(h,ps.PS5000A_CHANNEL["PS5000A_CHANNEL_"+ch],0,dc,rng,0.0))
        assert_pico_ok(ps.ps5000aSetChannel(h,channel,1,dc,rng,0.0))
        assert_pico_ok(ps.ps5000aSetSimpleTrigger(h,0,channel,0,2,0,0))
        checkpoint()
        print("PicoScope abierto. No se cerrara entre condiciones.",flush=True)
        for cond,name,instructions in CONDITIONS:
            nrep=1 if cond=="REF" else opt.repetitions
            for rep in range(1,nrep+1):
                attempt=0
                while True:
                    print("\n=== {} / {} / R{:02d} ===\n{}".format(cond,name,rep,instructions),flush=True)
                    print("Reestablece la condicion y deja estabilizar el montaje; no conectes el scope a la red.")
                    if cond not in ("REF","SHORT"):
                        print("Verifica masas con multimetro antes de conectar, con diferencia AC/DC no significativa. No uses salida del generador.")
                    cmd=ask("ENTER para capturar, s para omitir esta repeticion, q para terminar: ").lower()
                    if cmd=="q":
                        aborted=True; break
                    if cmd=="s":
                        ledger.append(dict(condition=cond,repetition=rep,status="SKIPPED",utc=now()))
                        checkpoint(); break
                    if cmd:
                        continue
                    notes=ask("Notas reales (alimentacion, posicion, carga, identificador RAW Arduino; obligatorio): ")
                    if not notes:
                        print("Introduce notas reales antes de capturar."); continue
                    attempt+=1
                    dest=out/cond/("R{:02d}-attempt{:02d}".format(rep,attempt))
                    dest.mkdir(parents=True,exist_ok=False)
                    rows=[]
                    record=dict(condition=cond,name=name,repetition=rep,attempt=attempt,
                                path=str(dest.relative_to(out)),instructions=instructions,
                                operator_notes=notes,started_utc=now(),status="INCOMPLETE")
                    write_json(dest/"report.json",record)
                    try:
                        for profile in PROFILES:
                            row=capture(dest,cond,rep,profile,attempt,notes)
                            rows.append(row)
                            write_csv(dest/"summary.csv",rows)
                        good=all(not r["clipping"] and r["record_complete"] for r in rows)
                        if cond=="REF":
                            long=rows[0]
                            f=long.get("peak_10_5000_hz",0)
                            # Broad sanity gate, not a calibration tolerance.
                            good=good and 990<=f<=1010 and 2.0<=long["p99_minus_p01_V"]<=4.0
                            record["reference_sanity_gate"]="dominant 10-5000 Hz peak in 990-1010 Hz and p99-p01 2-4 V; broad functional check, not calibration"
                        print("Control tecnico:", "PASS" if good else "REVIEW_REQUIRED",flush=True)
                        record["technical_status"]="PASS" if good else "REVIEW_REQUIRED"
                        while True:
                            result=ask("a aceptar, r repetir conservando datos, s omitir, q finalizar: ").lower()
                            if result in ("a","r","s","q"):
                                break
                        if result=="a" and not good:
                            print("No se puede aceptar una captura que no supera el control tecnico.")
                            result="r"
                        record["status"]={"a":"ACCEPTED","r":"RETRY","s":"SKIPPED","q":"STOPPED"}[result]
                    except BaseException as e:
                        record["status"]="INCOMPLETE"
                        record["error"]="{}: {}".format(type(e).__name__,e)
                        raise
                    finally:
                        record["finished_utc"]=now()
                        record["blocks"]=len(rows)
                        write_json(dest/"report.json",record)
                        manifest(dest)
                        ledger.append(record)
                        checkpoint()
                    if result=="q":
                        aborted=True; break
                    if result=="r":
                        continue
                    break
                if aborted: break
            if aborted: break
            if cond=="REF" and not any(r["condition"]=="REF" and r["status"]=="ACCEPTED" for r in ledger):
                print("Referencia no validada: campaña detenida antes de conectar al Arduino.")
                aborted=True; break
    except BaseException as e:
        errors.append("{}: {}".format(type(e).__name__,e))
        print(errors[-1],file=sys.stderr)
    finally:
        if opened:
            for name in ("ps5000aStop","ps5000aCloseUnit"):
                try:
                    print("Executing "+name+"...",flush=True)
                    s=getattr(ps,name)(h); close_results[name]=int(s)
                    print("{}: status={}".format(name,s),flush=True)
                    assert_pico_ok(s)
                except Exception as e:
                    errors.append("{}: {}".format(name,e))
        accepted={(r["condition"],r["repetition"]) for r in ledger if r["status"]=="ACCEPTED"}
        expected={(c[0],rep) for c in CONDITIONS for rep in range(1,(1 if c[0]=="REF" else opt.repetitions)+1)}
        meta.update(finished_utc=now(),accepted_repetitions=len(accepted),
                    expected_repetitions=len(expected),
                    missing_repetitions=[list(v) for v in sorted(expected-accepted)],
                    status="PASS" if not errors and not aborted and accepted==expected else "REVIEW_REQUIRED")
        checkpoint()
        write_csv(out/"ledger.csv",[{k:v for k,v in r.items() if not isinstance(v,(list,dict))} for r in ledger])
        manifest(out)
        print("EMS_ANA_CAMPAIGN:",meta["status"],flush=True)
        print("Output:",out,flush=True)
    return 0 if meta["status"]=="PASS" else 1

if __name__=="__main__":
    sys.exit(main())
