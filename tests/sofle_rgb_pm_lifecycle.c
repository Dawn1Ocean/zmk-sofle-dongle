#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#define STRIP_NUM_PIXELS 7
#define K_FOREVER 0
#define K_NO_WAIT 0
#define K_MSEC(x) (x)
#define CONFIG_ZMK_RGB_UNDERGLOW_EXT_POWER 1
#define IS_ENABLED(x) (x)
#define LOG_ERR(...) do {} while(0)
struct k_work {int value;};
struct device {int value;};
struct led_rgb {uint8_t r,g,b;};
enum pm_device_state { PM_DEVICE_STATE_ACTIVE, PM_DEVICE_STATE_SUSPENDED };
enum pm_device_action { PM_DEVICE_ACTION_RESUME, PM_DEVICE_ACTION_SUSPEND };
enum {UNDERGLOW_EFFECT_SOLID,UNDERGLOW_EFFECT_BREATHE,UNDERGLOW_EFFECT_SPECTRUM,UNDERGLOW_EFFECT_SWIRL};
static struct {bool on; int animation_step, current_effect;} state;
static struct device device;
static const struct device *rgb_spi=&device,*led_strip=&device,*ext_power=&device;
static struct led_rgb pixels[STRIP_NUM_PIXELS];
static int sofle_rgb_lock, underglow_tick, underglow_off_work;
static int held, writes, resumes, suspends, pm_fail, power_fail, queued;
static enum pm_device_state hw=PM_DEVICE_STATE_ACTIVE;
static int pm_device_state_get(const struct device *dev,enum pm_device_state *value){*value=hw;return 0;}
static int pm_device_action_run(const struct device *dev,enum pm_device_action action){
    assert(held); if(pm_fail)return -EIO;
    if(action==PM_DEVICE_ACTION_RESUME){hw=PM_DEVICE_STATE_ACTIVE;resumes++;}
    else {hw=PM_DEVICE_STATE_SUSPENDED;suspends++;} return 0;
}
static void k_mutex_lock(int *m,int timeout){assert(!held);held=1;}
static void k_mutex_unlock(int *m){assert(held);held=0;}
static int led_strip_update_rgb(const struct device *dev,struct led_rgb *p,int n){assert(held && hw==PM_DEVICE_STATE_ACTIVE);assert(n==7);writes++;return 0;}
static void zmk_rgb_underglow_effect_solid(void){}
static void zmk_rgb_underglow_effect_breathe(void){}
static void zmk_rgb_underglow_effect_spectrum(void){}
static void zmk_rgb_underglow_effect_swirl(void){}
static int ext_power_enable(const struct device *dev){assert(held);return power_fail?-EIO:0;}
static int ext_power_disable(const struct device *dev){assert(held);return 0;}
static void k_timer_start(int *timer,int a,int b){assert(held);}
static void k_timer_stop(int *timer){assert(held);}
static int *zmk_workqueue_lowprio_work_q(void){return &queued;}
static void k_work_submit_to_queue(int *q,int *work){assert(held && !state.on);queued++;}
static int zmk_rgb_underglow_save_state(void){assert(!held);return 0;}
/* PATCHED_HANDLERS */
int main(void){
    state.on=false;
    zmk_rgb_underglow_tick(NULL);assert(!writes && !held);
    zmk_rgb_underglow_off_handler(NULL);assert(writes==1 && suspends==1 && hw==PM_DEVICE_STATE_SUSPENDED);
    zmk_rgb_underglow_off_handler(NULL);assert(writes==1 && suspends==1);
    assert(zmk_rgb_underglow_on()==0 && state.on && !held);
    zmk_rgb_underglow_off_handler(NULL);assert(suspends==1 && writes==1);
    pm_fail=1; zmk_rgb_underglow_tick(NULL);assert(writes==1 && !held);
    pm_fail=0; zmk_rgb_underglow_tick(NULL);assert(writes==2 && resumes==1 && hw==PM_DEVICE_STATE_ACTIVE);
    assert(zmk_rgb_underglow_off()==0 && !state.on && queued==1 && !held);
    zmk_rgb_underglow_tick(NULL);assert(writes==2);
    pm_fail=1;zmk_rgb_underglow_off_handler(NULL);assert(writes==3 && suspends==1 && !held);
    pm_fail=0;zmk_rgb_underglow_off_handler(NULL);assert(writes==4 && suspends==2 && hw==PM_DEVICE_STATE_SUSPENDED);
    power_fail=1;assert(zmk_rgb_underglow_on()!=0 && !state.on && !held);
    puts("Sofle native RGB lifecycle passed");
    return 0;
}
