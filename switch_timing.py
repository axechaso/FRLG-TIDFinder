"""Independent timing model for the English FireRed Switch route.

No ROM, simulator profile, console commands or reads. A tick is one count of
the game's 16-bit timer. Sampling both axes costs O(m + n) soft resets.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from statistics import median


def delta(a,b):
    return ((a-b+32768)&65535)-32768


def middle(values):
    """Median on an arc shorter than half the counter range."""
    values=list(values)
    first=values[0]
    return (first+round(median(delta(v,first) for v in values)))&65535


@dataclass(frozen=True)
class Forecast:
    value:int
    paths:int
    scatter:int
    correction:int
    transfer:bool=False


def standard(r):
    # Do not silently mix arbitrary keyboard timings or a different name.
    return r.menu_at==540 and r.letter==90 and r.plus==130 and r.taps in ((),(180,),(180,230))


def phase(taps,zero=3):
    # English Switch, name A and START at +130. Calibrated on the console.
    # Later phases for multiple pages need further hardware confirmation.
    return (zero+2*len(taps))%8


def estimate_delay(records,zero=3):
    """Use contrasts from the very same hardware timing group.

    If no pair crosses the observed phase boundary we refuse to apply the
    model. The emulator's delay is deliberately not a default.
    """
    controls=defaultdict(lambda:defaultdict(list))
    for r,counts in records.items():
        if standard(r):
            group=controls[r.base,r.f1,r.f2][r.f2%8==phase(r.taps,zero)]
            group.extend(counts.elements())
    diffs=[]
    for variants in controls.values():
        if not variants.get(False) or not variants.get(True):continue
        d=delta(middle(variants[True]),middle(variants[False]))
        if 1100<=d<=3000:diffs.append(d)
    return round(median(diffs)) if diffs else None


class ClockTable:
    """Predict from three different observed points, or a keyboard contrast.

    In the plane (x=entry, y=exit) the counter is end[y]-start[x]+delay.
    We only use other combinations of the two axes; no extrapolation of
    audio timing from one frame to another. Group by real received keys.
    """
    def __init__(self,records,*,delay=None,base=1081,omit=None,zero=3):
        self.base=base
        self.zero=zero
        self.delay=estimate_delay(records,zero) if delay is None else delay
        self.cells={}
        self.spreads={}
        self.by_x=defaultdict(dict)
        self.by_y=defaultdict(dict)
        self.by_layout=defaultdict(dict)
        self.hits=defaultdict(list)
        self.skipped=0
        if self.delay is None:return
        raw=defaultdict(list)
        for r,c in records.items():
            if r.base!=base or not standard(r) or not c:continue
            key=r.f1,r.end
            if key==omit:continue
            h=self.offset(r.f2,r.taps)
            hits=list(c.elements())
            values=[(t-h)&65535 for t in hits]
            self.hits[r.f1,r.f2,r.taps].extend(hits)
            self.by_layout[key][r.taps]=middle(values)
            raw[key].extend(values)
        for (x,y),values in raw.items():
            v=middle(values)
            deviations=[abs(delta(i,v)) for i in values]
            spread=max(deviations)
            if spread>320:
                self.skipped+=1
                continue
            self.cells[x,y]=self.by_x[x][y]=self.by_y[y][x]=v
            self.spreads[x,y]=spread

    def offset(self,f2,taps):
        return self.delay if f2%8==phase(taps,self.zero) else 0

    def paths(self,x,y):
        # Coalesce repeated observations at each point before crossing.
        for b,xb in self.by_x.get(x,{}).items():
            if b==y:continue
            for a,ay in self.by_y.get(y,{}).items():
                if a==x:continue
                corner=self.cells.get((a,b))
                if corner is None:continue
                yield (xb+ay-corner)&65535,max(self.spreads[x,b],self.spreads[a,y],self.spreads[a,b])

    def predict(self,x,f2,taps=(),*,transfer=True):
        if self.delay is None or taps not in ((),(180,),(180,230)):return None
        y=x+f2
        corrected=self.offset(f2,taps)
        paths=list(self.paths(x,y))
        if not paths:
            if not transfer or (x,y) not in self.cells:return None
            # Changing keyboard layout can supply a second hypothesis but
            # never reuse the same layout as both input and test label.
            alternatives=[v for k,v in self.by_layout[x,y].items() if k!=taps]
            if not alternatives:return None
            value=middle(alternatives)
            return Forecast((value+corrected)&65535,0,max(abs(delta(v,value)) for v in alternatives),
                            corrected,True)
        value=middle(v for v,s in paths)
        scatter=max(max(abs(delta(v,value)),s) for v,s in paths)
        if scatter>420:return None
        return Forecast((value+corrected)&65535,len(paths),scatter,corrected)

    def grid(self,layouts=((),(180,))):
        # Yield each unseen timing only once. A layout with the same
        # predicted TID as the unshifted route provides no extra coverage.
        for x in sorted(self.by_x):
            for y in sorted(self.by_y):
                f2=y-x
                if not 180<=f2<=7200:continue
                seen=set()
                for taps in layouts:
                    if taps and f2<taps[-1]+42:continue
                    if (x,f2,taps) in self.hits:continue
                    item=self.predict(x,f2,taps)
                    if item is None or item.value in seen:continue
                    if item.transfer and not any(self.offset(f2,t)!=item.correction for t in self.by_layout[x,y]):
                        continue
                    seen.add(item.value)
                    yield x,f2,taps,item

    def validation(self,records):
        """Leave out the whole timing cell, including other SELECT counts."""
        for r,values in sorted(records.items()):
            if r.base!=self.base or not standard(r):continue
            train={q:c for q,c in records.items() if (q.f1,q.end)!=(r.f1,r.end)}
            test=ClockTable(train,base=self.base,zero=self.zero)
            forecast=test.predict(r.f1,r.f2,r.taps,transfer=False)
            if forecast is not None:
                for actual in values.elements():
                    yield r,forecast,actual,delta(actual,forecast.value)
