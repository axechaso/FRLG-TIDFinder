#pragma once

// One outstanding transfer. An idle header has no deadline once the host
// is attached. A partial message or missing reader must not pin the service.
static bool transfer(bool tx, u32 size, bool idle, u32 *n) {
    u32 id=0;
    Event *event=tx?usbCommsGetWriteCompletionEvent(0):usbCommsGetReadCompletionEvent(0);
    if (!event) return false;
    Result rc=tx?usbCommsWriteAsync(wire,size,&id,0):usbCommsReadAsync(wire,size,&id,0);
    if (R_FAILED(rc)) return false;
    u64 deadline=now()+900*MS;
    for (;;) {
        tick_pad();
        u64 timeout=100*MS;
        if (release_at) {
            u64 t=now();
            timeout=release_at<=t?0:release_at-t;
            if (timeout>100*MS) timeout=100*MS;
        }
        rc=eventWait(event,timeout);
        if (R_SUCCEEDED(rc)) break;
        if (R_VALUE(rc)!=KERNELRESULT(TimedOut) || !connected() || (!idle && now()>=deadline))
            return false;
    }
    tick_pad();
    rc=tx?usbCommsGetWriteResult(id,n,0):usbCommsGetReadResult(id,n,0);
    return R_SUCCEEDED(rc) && *n && *n<=size && (!tx || *n==size);
}

