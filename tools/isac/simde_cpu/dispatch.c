#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "kernels.h"
#if defined(__x86_64__)
#include <cpuid.h>
#endif
extern const struct kernels impl_0;
#if defined(__x86_64__) && !defined(BASE_ONLY)
extern const struct kernels impl_3;
#endif
static const struct kernels *ops = &impl_0;

#if (defined(__x86_64__) && !defined(BASE_ONLY)) || defined(TEST)
int use_v3(unsigned xcr0, int supported, const char *mode)
{
  // XMM and YMM must both be enabled by the OS.
  return supported && (xcr0 & 6) == 6 && (!mode || !strcmp(mode, "v3"));
}
#endif

#if defined(__x86_64__) && !defined(BASE_ONLY)
static unsigned os_state(void)
{
  unsigned a,b,c,d;
  if (!__get_cpuid(1,&a,&b,&c,&d) || (c & (bit_OSXSAVE|bit_AVX)) != (bit_OSXSAVE|bit_AVX))
    return 0;
  __asm__ volatile ("xgetbv":"=a"(a),"=d"(d):"c"(0));
  return a;
}
__attribute__((constructor)) static void dispatch(void)
{
  __builtin_cpu_init();
  if (use_v3(os_state(), __builtin_cpu_supports("x86-64-v3"), getenv("ISAC_SIMD_MAX")))
    ops = &impl_3;
}
#endif

API int isac_selected_tier(void) {return ops->level;}
API void isac_gram(const float *x,const float *y,int rows,int n,int lag,double *z)
{
  ops->gram(x,y,rows,n,lag,z);
}
API void isac_scores(const float *x,const float *y,int rows,int n,int lag,double *z)
{
  ops->scores(x,y,rows,n,lag,z);
}
API void isac_mix(const float *x,const float *g,float *out,int rows,int n)
{
  ops->mix(x,g,out,rows,n);
}
API void isac_cross(float *x,float *y,size_t n,int power) {ops->cross(x,y,n,power);}
API void isac_project(const float *x,const float *h,float *out,size_t n) {ops->project(x,h,out,n);}
API void isac_phase(const float *x,float *out,size_t n) {ops->phase(x,out,n);}
API void isac_maximum(const float *x,float *t,float *y,int rows,int cols,int r) {ops->maximum(x,t,y,rows,cols,r);}
API void isac_active(const float *x,unsigned char *flags,int rows,int n) {ops->active(x,flags,rows,n);}
