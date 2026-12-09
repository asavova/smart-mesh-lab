"""Compare predictions to independent measured RSSI observations, without fitting."""
import argparse
import csv
import json
from math import sqrt,isfinite
from .importer import load_plan
from .rf import predict,RadioSettings


def evaluate(model,rows,settings=RadioSettings()):
    errors=[]
    for row in rows:
        a=tuple(float(row[f"tx_{axis}"]) for axis in "xyz")
        b=tuple(float(row[f"rx_{axis}"]) for axis in "xyz")
        observed=float(row["rssi_dbm"])
        if not all(isfinite(x) for x in (*a,*b,observed)):
            raise ValueError("Measurement contains non-finite value")
        errors.append(predict(model,a,b,settings).rx_dbm-observed)
    if not errors:
        raise ValueError("No measured observations; validation cannot be claimed")
    return {"count":len(errors),"bias_db":sum(errors)/len(errors),
            "mae_db":sum(abs(x) for x in errors)/len(errors),
            "rmse_db":sqrt(sum(x*x for x in errors)/len(errors))}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("measurements")
    parser.add_argument("--tx-dbm",type=float,required=True)
    parser.add_argument("--antenna-gain-db",type=float,required=True)
    args=parser.parse_args()
    with open(args.measurements,newline="",encoding="utf-8-sig") as file:
        print(json.dumps(evaluate(load_plan(args.plan),csv.DictReader(file),
                   RadioSettings(tx_dbm=args.tx_dbm,antenna_gain_db=args.antenna_gain_db)),indent=2))


if __name__=="__main__":
    main()
