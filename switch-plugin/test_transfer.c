/* Exercise the exact firmware transfer loop with a deterministic fake clock.
 * This tests timeout policy, not the USB driver or the Switch hardware. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
typedef uint32_t u32;
typedef uint64_t u64;
typedef int Event;
typedef int Result;
#define MS 1000000ULL
#define R_FAILED(rc) ((rc)!=0)
#define R_SUCCEEDED(rc) ((rc)==0)
#define R_VALUE(rc) (rc)
#define KERNELRESULT(key) 1
static Event event_value;
static unsigned char wire[4096];
static u64 time_ns, release_at, lifted;
static int ready_after, unplug_after, polls;
static u32 payload;
static bool fail_start;

static u64 now(void) {return time_ns;}
static bool connected(void) {return polls<unplug_after;}
static void tick_pad(void) {
    if (release_at && now()>=release_at) {
        lifted=now();
        release_at=0;
    }
}
static Event *completion(u32 interface_id) {
    assert(interface_id==0);
    return &event_value;
}
static Result submit(void *p, u32 size, u32 *id, u32 interface_id) {
    assert(p==wire && size<=4096 && interface_id==0);
    *id=13;
    return fail_start ? 2 : 0;
}
static Result eventWait(Event *event, u64 timeout) {
    assert(event==&event_value);
    assert(timeout<=100*MS);
    ++polls;
    assert(polls<200);
    if (polls>=ready_after) return 0;
    time_ns+=timeout;
    return 1;
}
static Result finish(u32 id, u32 *n, u32 interface_id) {
    assert(id==13 && interface_id==0);
    *n=payload;
    return 0;
}
#define usbCommsGetReadCompletionEvent completion
#define usbCommsGetWriteCompletionEvent completion
#define usbCommsReadAsync submit
#define usbCommsWriteAsync submit
#define usbCommsGetReadResult finish
#define usbCommsGetWriteResult finish
#include "transfer.h"

static void restart(void) {
    time_ns=lifted=release_at=0;
    ready_after=unplug_after=100;
    polls=0; payload=4; fail_start=false;
}
int main(void) {
    u32 n=0;
    restart();
    assert(!transfer(false,22,false,&n) && now()==900*MS);
    restart();
    assert(!transfer(true,4,false,&n) && now()==900*MS);
    restart();
    ready_after=30; release_at=50*MS;
    assert(transfer(false,4,true,&n) && n==4 && now()>900*MS && lifted==50*MS);
    restart();
    unplug_after=3;
    assert(!transfer(false,4,true,&n) && now()==300*MS);
    restart();
    ready_after=1;
    assert(transfer(false,4,true,&n));
    payload=0;
    assert(!transfer(false,4,true,&n));
    payload=3;
    assert(!transfer(true,4,false,&n));
    payload=9;
    assert(!transfer(false,4,true,&n));
    restart();
    fail_start=true;
    assert(!transfer(true,4,false,&n) && !polls);
    puts("transfer tests passed");
    return 0;
}
