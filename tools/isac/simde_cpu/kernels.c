#include <math.h>
#include <simde/x86/avx2.h>
#include <simde/x86/fma.h>
#include "kernels.h"

typedef simde__m256 V;
#define load simde_mm256_loadu_ps
#define store simde_mm256_storeu_ps
#define splat simde_mm256_set1_ps
#define mul simde_mm256_mul_ps
#define add simde_mm256_add_ps
#define sub simde_mm256_sub_ps
#define vmax simde_mm256_max_ps

static inline V exchange(V a)
{
  return simde_mm256_shuffle_ps(a, a, 0xb1);
}

static inline V product(V a, V re, V im)
{
  return simde_mm256_addsub_ps(mul(a, re), mul(exchange(a), im));
}

static void mix(const float *tx, const float *g, float *out, int rows, int width)
{
  V ar = splat(g[0]), ai = splat(g[1]), br = splat(g[2]), bi = splat(g[3]);
  for (int r = 0; r < rows; ++r) {
    const float *a = tx + 4 * width * r;
    const float *b = a + 2 * width;
    float *y = out + 2 * width * r;
    int j = 0;
    for (; j + 8 <= 2 * width; j += 8)
      store(y + j, add(product(load(a + j), ar, ai), product(load(b + j), br, bi)));
    for (; j < 2 * width; j += 2) {
      y[j] = (a[j]*g[0] - a[j+1]*g[1]) + (b[j]*g[2] - b[j+1]*g[3]);
      y[j+1] = (a[j]*g[1] + a[j+1]*g[0]) + (b[j]*g[3] + b[j+1]*g[2]);
    }
  }
}

// Compute both frequency products while the references are still in cache.
static void cross(float *restrict x, float *restrict y, size_t n, int power)
{
  const V sign = simde_mm256_setr_ps(0,-0.f,0,-0.f,0,-0.f,0,-0.f);
  const V even = simde_mm256_castsi256_ps(simde_mm256_setr_epi32(-1,0,-1,0,-1,0,-1,0));
  size_t j = 0;
  for (; j + 4 <= n; j += 4) {
    float *a = x + 2*j, *b = y + 2*j;
    V z = load(a);
    V h = simde_mm256_xor_ps(z, sign);
    V y0 = load(b);
    V other = mul(exchange(h), simde_mm256_movehdup_ps(y0));
    store(b, simde_mm256_fmaddsub_ps(h, simde_mm256_moveldup_ps(y0), other));
    if (power) {
      V p = mul(z,z);
      store(a, simde_mm256_and_ps(add(p, exchange(p)), even));
    } else {
      store(a,h);
    }
  }
  for (; j < n; ++j) {
    const float a = x[2*j], b = x[2*j+1], c = y[2*j], d = y[2*j+1];
    y[2*j] = c*a + d*b;
    y[2*j+1] = d*a - c*b;
    x[2*j] = power ? a*a+b*b : a;
    x[2*j+1] = power ? 0 : -b;
  }
}

// Columns 12..53 of the 66-tap Hermitian model. Accumulate taps in their original order.
static void project(const float *kernel, const float *h, float *out, size_t rows)
{
  for (size_t r = 0; r < rows; ++r) {
    V sums[10];
    for (int j = 0; j < 10; ++j)
      sums[j] = simde_mm256_setzero_ps();
    simde__m128 tail = simde_mm_setzero_ps();
    for (int k = 0; k < 66; ++k) {
      const float *x = kernel + 2*(131*r + 12 + k);
      const V re = splat(h[2*k]), im = splat(h[2*k+1]);
      for (int j = 0; j < 10; ++j)
        sums[j] = add(sums[j], product(load(x+8*j), re, im));
      simde__m128 a = simde_mm_loadu_ps(x+80);
      simde__m128 b = simde_mm_shuffle_ps(a,a,0xb1);
      tail = simde_mm_add_ps(tail, simde_mm_addsub_ps(simde_mm_mul_ps(a,simde_mm_set1_ps(h[2*k])),
                                                     simde_mm_mul_ps(b,simde_mm_set1_ps(h[2*k+1]))));
    }
    for (int j = 0; j < 10; ++j)
      store(out + r*84 + j*8, sums[j]);
    simde_mm_storeu_ps(out + r*84 + 80,tail);
  }
}

static inline V poly(V x, V a, float b)
{
  return add(mul(x,a),splat(b));
}

// Range reduction to [-pi/4,pi/4]. Split pi/2 keeps the high products exact at these quadrant indices.
static void phase(const float *x, float *out, size_t n)
{
  size_t i = 0;
  for (; i + 8 <= n; i += 8) {
    V a = load(x+i);
    V mag = simde_mm256_andnot_ps(splat(-0.f),a);
    if (simde_mm256_movemask_ps(simde_mm256_cmp_ps(mag,splat(8192.f),SIMDE_CMP_LE_OQ)) != 255) {
      for (int j = 0; j < 8; ++j) {
        out[2*(i+j)] = cosf(x[i+j]);
        out[2*(i+j)+1] = sinf(x[i+j]);
      }
      continue;
    }
    V half = simde_mm256_or_ps(splat(.5f),simde_mm256_and_ps(a,splat(-0.f)));
    simde__m256i q = simde_mm256_cvttps_epi32(add(mul(a,splat(0.63661977236758134f)),half));
    V f = simde_mm256_cvtepi32_ps(q);
    V r = sub(a,mul(f,splat(1.5703125f)));
    r = sub(r,mul(f,splat(0.0004837512969970703125f)));
    r = sub(r,mul(f,splat(7.549789954891882e-8f)));
    V z = mul(r,r);
    V s = poly(z,splat(1.f/362880),-1.f/5040);
    s = poly(z,s,1.f/120);
    s = poly(z,s,-1.f/6);
    s = add(r,mul(mul(z,r),s));
    V c = poly(z,splat(-1.f/3628800),1.f/40320);
    c = poly(z,c,-1.f/720);
    c = poly(z,c,1.f/24);
    c = poly(z,c,-.5f);
    c = poly(z,c,1.f);
    V odd = simde_mm256_castsi256_ps(simde_mm256_slli_epi32(q,31));
    V sign = simde_mm256_and_ps(simde_mm256_castsi256_ps(simde_mm256_slli_epi32(q,30)),splat(-0.f));
    V sn = simde_mm256_xor_ps(simde_mm256_blendv_ps(s,c,odd),sign);
    V cs = simde_mm256_xor_ps(simde_mm256_blendv_ps(c,s,odd),simde_mm256_xor_ps(sign,odd));
    V lo = simde_mm256_unpacklo_ps(cs,sn);
    V hi = simde_mm256_unpackhi_ps(cs,sn);
    store(out+2*i,simde_mm256_permute2f128_ps(lo,hi,0x20));
    store(out+2*i+8,simde_mm256_permute2f128_ps(lo,hi,0x31));
  }
  for (; i < n; ++i) {
    out[2*i] = cosf(x[i]);
    out[2*i+1] = sinf(x[i]);
  }
}

// Separable max filter. Truncating to in-bounds neighbours equals nearest-edge extension.
static void maximum(const float *x, float *t, float *y, int rows, int cols, int r)
{
  for (int i = 0; i < rows; ++i) {
    int j = 0;
    const int a = i < r ? 0 : i-r;
    const int b = i+r >= rows ? rows-1 : i+r;
    for (; j+8 <= cols; j+=8) {
      V v = load(x+a*cols+j);
      for (int k = a+1; k <= b; ++k)
        v = vmax(v,load(x+k*cols+j));
      store(t+i*cols+j,v);
    }
    for (; j < cols; ++j) {
      float v = x[a*cols+j];
      for (int k = a+1; k <= b; ++k)
        v = v > x[k*cols+j] ? v : x[k*cols+j];
      t[i*cols+j] = v;
    }
  }
  for (int i = 0; i < rows; ++i) {
    const float *a = t + i*cols;
    float *b = y + i*cols;
    int j = 0;
    while (j < cols) {
      if (j >= r && j+8+r <= cols) {
        V v = load(a+j-r);
        for (int k = 1-r; k <= r; ++k)
          v = vmax(v,load(a+j+k));
        store(b+j,v);
        j += 8;
      } else {
        float v = a[j];
        for (int k = -r; k <= r; ++k)
          if (j+k >= 0 && j+k < cols && a[j+k] > v)
            v = a[j+k];
        b[j++] = v;
      }
    }
  }
}

static void active(const float *x, unsigned char *flags, int rows, int width)
{
  for (int i = 0; i < rows; ++i) {
    int j = 0;
    const float *p = x+2*i*width;
    for (; j+8 <= 2*width; j+=8)
      if (simde_mm256_movemask_ps(simde_mm256_cmp_ps(load(p+j),simde_mm256_setzero_ps(),SIMDE_CMP_NEQ_UQ)))
        break;
    for (; j < 2*width && p[j]==0.f; ++j) {}
    flags[i] = j < 2*width;
  }
}

extern IQFn isac_gram, isac_scores;
const struct kernels JOIN(impl_,LEVEL) = {LEVEL, isac_gram, isac_scores, mix, cross, project, phase, maximum, active};
