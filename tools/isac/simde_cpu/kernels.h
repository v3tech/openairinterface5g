#pragma once
#include <stddef.h>

typedef void IQFn(const float *,const float *,int,int,int,double *);
struct kernels {
  int level;
  IQFn *gram, *scores;
  void (*mix)(const float *,const float *,float *,int,int);
  void (*cross)(float *,float *,size_t,int);
  void (*project)(const float *,const float *,float *,size_t);
  void (*phase)(const float *,float *,size_t);
  void (*maximum)(const float *, float *, float *, int, int, int);
  void (*active)(const float *,unsigned char *,int,int);
};
#define API __attribute__((visibility("default")))
#define JOIN_(a,b) a##b
#define JOIN(a,b) JOIN_(a,b)
