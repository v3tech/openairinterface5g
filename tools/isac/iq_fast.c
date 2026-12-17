/* CI16->complex64 conversion stays in Python. Rows in these kernels are
 * contiguous, interleaved float32 I/Q. Accumulate sums in double precision. */
#include <math.h>
#include <stddef.h>

static inline void dot(const float *a, const float *b, int n, double *result)
{
    double re=0, im=0;
    #pragma omp simd reduction(+:re,im)
    for (int k=0;k<n;k++) {
        re+=(double)a[2*k]*b[2*k]+(double)a[2*k+1]*b[2*k+1];
        im+=(double)a[2*k]*b[2*k+1]-(double)a[2*k+1]*b[2*k];
    }
    result[0]+=re;
    result[1]+=im;
}

void isac_gram(const float *tx, const float *rx, int rows, int n, int lag, double *out)
{
    for (int i=0;i<rows;i++) {
        const float *a=tx+4*n*i, *b=a+2*n, *y=rx+2*(n*i+lag);
        dot(a,a,n-lag,out);
        dot(b,b,n-lag,out+2);
        dot(a,b,n-lag,out+4);
        dot(a,y,n-lag,out+6);
        dot(b,y,n-lag,out+8);
    }
}
void isac_scores(const float *tx, const float *rx, int rows, int n, int lag, double *out)
{
    double energies[200];
    for (int i=0;i<rows;i++) {
        double v[2]={0};
        const float *y=rx+2*n*i;
        dot(y+2*lag,y+2*lag,n-lag,v);
        energies[i]=sqrt(v[0]);
        if (!v[0] && lag) dot(y,y,lag,v);
        out[4*i]=v[0]>0;
    }
    for (int i=0;i<rows;i++) {
        const float *a=tx+2*n*i;
        double v[2]={0};
        dot(a,a,n-lag,v);
        double e=sqrt(v[0]);
        for (int j=0;j<3;j++) {
            int r=i+2*(j-1);
            if (r<0 || r>=rows) continue;
            double c[2]={0};
            dot(a,rx+2*(r*n+lag),n-lag,c);
            out[4*i+j+1]=hypot(c[0],c[1])/fmax(e*energies[r],1.);
        }
    }
}
