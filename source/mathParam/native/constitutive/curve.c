/* mathParam: strict binary64 implementation of the bundled soil.py scalar loops.
 * One call returns column-major [axial,q,p,ev,pore,voidr] or zero for Python replay.
 * The original step sequence is supplied by soil._steps, including the ISO prefix.
 */
#include <float.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>

enum Family { CSUH, UH, MCC, MC, EB };
enum Path { ISO, CD, CU, K0, CP };
enum Column { AXIAL, SHEAR, MEAN, VOLUME, PORE, VOID_RATIO, COLUMNS };

typedef struct { double x, y, z; } Vec;
typedef struct { double a,b,c,d,e,f,g,h,i; } Compliance;
typedef struct { double s1,s2,s3,e2,e3; } Increment;
typedef struct { double p,qr,q; Vec grad; } Transform;
typedef struct {
    int family, path;
    const double *par;
    double b, e0, diff2;
    double s1, s2, s3, e1, e2, e3;
    double ck, cp, ps, pc, ssmax, m4;
    double sin_phi, cos_phi, sin_psi;
    int yielded;
} State;

static const double third = 0.33333333333333333333;
static const double pi = 3.14159265358979323846;

/* CPython float ** int uses the CRT pow function. Do not replace powers by
 * algebraically equivalent products; one ulp can flip the branch near ISO. */
static double (__cdecl *const power)(double, double) = pow;
static double sq(double x) { return power(x, 2.0); }
static double fourth(double x) { return power(x, 4.0); }

static Compliance elastic(double E, double nu) {
    double a = 1.0/E, c = -nu/E;
    return (Compliance){a,c,c,c,a,c,c,c,a};
}

static Compliance plastic(Compliance C, double factor, Vec df, Vec dg) {
    double a = factor*dg.x, b = factor*dg.y, c = factor*dg.z;
    return (Compliance){C.a+a*df.x, C.b+a*df.y, C.c+a*df.z,
                        C.d+b*df.x, C.e+b*df.y, C.f+b*df.z,
                        C.g+c*df.x, C.h+c*df.y, C.i+c*df.z};
}

static Increment increment(const State *s, double de, Compliance C) {
    double b = s->b;
    switch (s->path) {
        case ISO: {
            double x = de/(C.a+C.b+C.c);
            return (Increment){x,x,x,de,de};
        }
        case CD: {
            double x = de/(C.a+b*C.b);
            return (Increment){x,b*x,0,(C.d+b*C.e)*x,(C.g+b*C.h)*x};
        }
        case CU: {
            double a = C.a+C.d+C.g+b*(C.b+C.e+C.h);
            double d = C.c+C.f+C.i+(1-b)*(C.b+C.e+C.h);
            double x = de/(C.a+b*C.b-a*((1-b)*C.b+C.c)/d);
            double z = -a*x/d;
            return (Increment){x,b*x+(1-b)*z,z,
                (C.d+b*C.e)*x+((1-b)*C.e+C.f)*z,
                (C.g+b*C.h)*x+((1-b)*C.h+C.i)*z};
        }
        case K0: {
            double det = b*(C.b*C.d-C.a*C.e-C.c*C.e+C.b*C.f)
                         -C.c*C.d+C.a*C.e+C.a*C.f-C.b*C.d;
            double x = (C.e-b*C.e+C.f)*de/det;
            double y = (-C.d+b*(C.d+C.f))*de/det;
            double z = (C.d+b*C.e)*de/(b*(C.b*C.d+C.a*C.e+C.c*C.e-C.b*C.f)
                         +C.c*C.d-C.a*C.e-C.a*C.f+C.b*C.d);
            return (Increment){x,y,z,0,0};
        }
        default: { /* constant mean pressure */
            double t = de/((b-2)*C.a+(1-2*b)*C.b+(1+b)*C.c);
            double x = (b-2)*t, y = (1-2*b)*t, z = (1+b)*t;
            return (Increment){x,y,z,C.d*x+C.e*y+C.f*z,C.g*x+C.h*y+C.i*z};
        }
    }
}

/* Compute this invariant once per node. In a conventional triaxial test
 * the two identical differences have exactly the same binary64 value. */
static double stress_difference(const State *s) {
    double d12 = sq(s->s1-s->s2);
    if (s->s2 == s->s3) return d12+d12;
    return d12+sq(s->s2-s->s3)+sq(s->s1-s->s3);
}

static Transform smp(const State *s) {
    double x = s->s1, y = s->s2, z = s->s3;
    double i1 = x+y+z, i2 = x*y+y*z+z*x, i3 = x*y*z;
    double det = i1*i2-9*i3;
    double den = det < 1e-20 ? 1e-20 : det;
    double f = sqrt((i1*i2-i3)/den);
    double d = 3*f-1;
    double qr = 1.0/sqrt(2.0)*sqrt(s->diff2);
    double h = f*sq(d)*sq(den);
    double a = 2/d+24*i1*i2*i3/h, v = 24*i1*i1*i3/h, w = -24*i1*i1*i2/h;
    return (Transform){i1/3,qr < 1e-20 ? 1e-20 : qr,2*i1/d,
                       {a+v*(y+z)+w*(y*z),a+v*(x+z)+w*(x*z),a+v*(x+y)+w*(x*y)}};
}

static Vec mapped(const State *s, Transform t) {
    return (Vec){t.p+t.q*(s->s1-t.p)/t.qr, t.p+t.q*(s->s2-t.p)/t.qr,
                 t.p+t.q*(s->s3-t.p)/t.qr};
}

static Vec gradient(double pressure_term, double fq, Vec dq) {
    return (Vec){pressure_term+fq*dq.x,pressure_term+fq*dq.y,pressure_term+fq*dq.z};
}

static Vec deviator(Vec t, double q) {
    return (Vec){(2*t.x-t.y-t.z)/(2*q), (2*t.y-t.x-t.z)/(2*q), (2*t.z-t.x-t.y)/(2*q)};
}

static int loading(Vec df, Increment a) {
    return df.x*a.s1+df.y*a.s2+df.z*a.s3 > 0;
}

static double volume(const State *s) { return s->e1+s->e2+s->e3; }
static double void_ratio(const State *s) { return s->e0-volume(s)*(1+s->e0); }
static double mean(const State *s) { return (s->s1+s->s2+s->s3)/3; }

static Increment csuh_step(const State *s, double de) {
    const double *a = s->par;
    double M=a[0], nu=a[1], k=a[2], lam=a[3];
    double Z = s->family == UH ? a[4] : a[5];
    double chi = s->family == UH ? 0 : a[6];
    double m = s->family == UH ? 0 : a[7];
    double ps = s->ps, m2 = M*M;
    Transform t = smp(s);
    double p = t.p, eta = t.q/p, r = eta*eta, u = m2-chi*r;
    double xi = Z-lam*log((p+ps)/(1+ps))
                -(lam-k)*log(((1+(1+chi)*eta*eta/u)*p+ps)/(p+ps))-void_ratio(s);
    double mf = 6/(sqrt(12*(3-M)/m2*exp(-xi/(lam-k))+1)+1);
    double mc = M*exp(-m*xi);
    double d = p*u*(m2+r+u*ps/p);
    double eta4 = fourth(eta);
    double fp = (s->m4-(1+3*chi)*m2*r-chi*eta4)/d;
    double fq = 2*m2*(1+chi)*eta/d;
    Vec df = gradient(fp/3, fq, t.grad);
    Compliance C = elastic(3*(1-2*nu)*(p+ps)/s->ck, nu);
    Increment ds = increment(s, de, C);
    if (!loading(df, ds)) return ds;
    double gp = (mc*mc-r)/(p*(mc*mc+r)), gq = 2*eta/(p*(mc*mc+r));
    Vec dg = gradient(gp/3, gq, deviator(mapped(s,t), t.q));
    double factor = s->cp*(fourth(mc)-eta4)/(fourth(mf)-eta4);
    return increment(s, de, plastic(C, factor/gp, df, dg));
}

/* The undrained MCC multiplier is solved jointly, including the gp=0 limit. */
static Increment mcc_cu(Compliance C, double cp, Vec df, Vec dg, double gp, double b, double de) {
    double bulk = C.a+C.b+C.c;
    double u1=(1+b)*bulk, u3=(2-b)*bulk;
    double v1=-cp*(df.x+b*df.y), v3=-cp*((1-b)*df.y+df.z);
    double x=gp*(u3-v3), y=gp*(v1-u1), z=u1*v3-u3*v1;
    double scale = de/((C.a+b*C.b)*x+((1-b)*C.b+C.c)*y+dg.x*z);
    double ds1=x*scale, ds3=y*scale, mult=z*scale;
    double ds2=b*ds1+(1-b)*ds3;
    return (Increment){ds1,ds2,ds3,C.d*ds1+C.e*ds2+C.f*ds3+dg.y*mult,
                       C.g*ds1+C.h*ds2+C.i*ds3+dg.z*mult};
}

static Increment mcc_step(State *s, double de) {
    double m=s->par[0], nu=s->par[1], x=s->s1, y=s->s2, z=s->s3;
    double p=mean(s), eta, q;
    Vec grad, axes;
    if ((x+y+z)*(x*y+y*z+z*x)-9*(x*y*z) > 0) {
        Transform t = smp(s);
        if (t.qr < 1e-15) t.qr = 1e-15;
        grad=t.grad; q=t.q; eta=q/p;
        axes=mapped(s,t);
    } else {
        double qr = (1.0/sqrt(2.0))*sqrt(s->diff2);
        eta=qr/p; q=qr < 1e-15 ? 1e-15 : qr;
        axes=(Vec){x,y,z};
        grad=deviator(axes,q);
    }
    Compliance C=elastic(3*(1-2*nu)*p/s->ck,nu);
    Increment trial=increment(s,de,C);
    s->yielded = s->yielded || s->path==ISO || p*(1+eta*eta/(m*m)) >= s->pc;
    if (!s->yielded) return trial;
    double r=sq(eta), m2=sq(m), den=p*m2*(m2+r);
    double fp=(s->m4-m2*r)/den, fq=2*m2*eta/den;
    Vec df=gradient(fp*third, fq, grad);
    if (!loading(df,trial)) return trial;
    double gp=(m2-r)/(p*(m2+r)), gq=2*eta/(p*(m2+r));
    Vec dg=gradient(gp*third,gq,deviator(axes,q));
    return s->path == CU ? mcc_cu(C,s->cp,df,dg,gp,s->b,de)
                         : increment(s,de,plastic(C,s->cp/gp,df,dg));
}

static Increment mc_step(const State *s, double de) {
    Compliance C = elastic(s->par[0],s->par[1]);
    Increment trial = increment(s,de,C);
    if (!(0.5*(s->s1-s->s3)-0.5*(s->s1+s->s3)*s->sin_phi
          -s->par[2]*s->cos_phi >= 0 && trial.s1 > 0))
        return trial;
    Transform t = smp(s);
    double gp = -2.0*s->sin_psi;
    Vec df = gradient(-2.0*s->sin_phi*third,1.0-third*s->sin_phi,t.grad);
    Vec dg = gradient(gp*third,1.0-third*s->sin_psi,deviator(mapped(s,t),t.q));
    return increment(s,de,plastic(C,1.0/gp,df,dg));
}

static Increment eb_step(State *s, double de) {
    const double *a=s->par;
    double pa=101.325, ratio=s->s3/pa;
    double angle=(a[4]-a[5]*log10(ratio))/180.0*3.14159265359;
    double phi_s=sin(angle);
    double sl=(1-phi_s)*(s->s1-s->s3)/(2*a[3]*cos(angle)+2*s->s3*phi_s);
    double rn=power(ratio,a[1]);
    double et=a[0]*pa*rn*sq(1-a[2]*sl), eur=2*a[0]*pa*rn, bt=a[6]*pa*power(ratio,a[7]);
    double ss=sl*power(ratio,0.25);
    double etp=ss>=s->ssmax ? et : (ss<=0.75*s->ssmax ? eur :
               et+((s->ssmax-ss)/(0.25*s->ssmax))*(eur-et));
    if (ss > s->ssmax) s->ssmax=ss;
    double nu=0.5*(1-etp/(3*bt));
    if (nu<0.001) nu=0.001;
    if (nu>0.499) nu=0.499;
    return increment(s,de,elastic(etp,nu));
}

static State initial(int family, int path, const double *a, double sc, double e0, double b) {
    State s={0};
    s.family=family; s.path=path; s.par=a; s.b=b; s.e0=e0;
    s.s1=sc+1e-8;
    s.s2=s.s3=sc;
    if (family==MC || family==EB) {
        double deg=family==MC ? a[3]+0.00001 : a[4];
        if (path==K0) s.s2=s.s3=s.s1*(1.0-sin(deg/180.0*pi));
        if (family==MC) {
            s.sin_phi=sin(deg*pi/180.0);
            s.cos_phi=cos(deg*pi/180.0);
            s.sin_psi=sin((a[4]+0.00001)*pi/180.0);
        }
    } else {
        if (path==K0) s.s2=s.s3=s.s1*(1-3*a[0]/(6+a[0]));
        s.m4=fourth(a[0]);
        s.ck=a[2]/(1+e0);
        s.cp=(a[3]-a[2])/(1+e0);
        if (family==MCC)
            s.pc=e0==a[4]-a[3]*log(sc) ? sc : exp((a[4]-e0-a[2]*log(sc))/(a[3]-a[2]));
        else
            s.ps=exp((a[4]-(family==UH ? a[4] : a[5]))/a[3])-1;
    }
    s.diff2=stress_difference(&s);
    return s;
}

static void advance(State *s, double de) {
    Increment a;
    switch(s->family) {
        case MC: a=mc_step(s,de); break;
        case EB: a=eb_step(s,de); break;
        case MCC: a=mcc_step(s,de); break;
        default: a=csuh_step(s,de);
    }
    s->s1+=a.s1; s->s2+=a.s2; s->s3+=a.s3;
    s->e1+=de; s->e2+=a.e2; s->e3+=a.e3;
    s->diff2=stress_difference(s);
}

static double precompress(int family, const double *a, double b, double piso, double eiso,
                          double p0, const double *steps, int n) {
    State s=initial(family,ISO,a,piso,eiso,b);
    double prev=mean(&s), v0=eiso;
    for (int j=1;j<n;++j) {
        advance(&s,steps[j-1]);
        double p=mean(&s), v=void_ratio(&s);
        if (!(p>0 && v>0 && isfinite(p) && isfinite(v))) break;
        if (prev < p0 && p0 < p) return v0+(v-v0)/(p-prev)*(p0-prev);
        prev=p; v0=v;
    }
    return 0;
}

static int integrate(int family, int path, const double *a, double piso, double eiso,
                     double p0, double e0, double b, double peak, int n,
                     const double *iso_steps, const double *steps, double *out) {
    if (piso<p0) e0=precompress(family,a,b,piso,eiso,p0,iso_steps,n);
    if (!(e0>0 && isfinite(e0))) return 0;
    State s=initial(family,path,a,p0,e0,b);
    for (int j=0;j<n;++j) {
        if (j) advance(&s,steps[j-1]);
        double p=mean(&s), e=void_ratio(&s);
        if (!(p>0 && e>0 && isfinite(p) && isfinite(e))) return 0;
        double shear=sqrt(0.5*s.diff2);
        out[AXIAL*n+j]=100*s.e1;
        out[SHEAR*n+j]=path==K0 ? s.s1 : shear;
        out[MEAN*n+j]=p;
        out[VOLUME*n+j]=100*volume(&s);
        out[PORE*n+j]=path==CU ? shear/3+p0-p : 0;
        out[VOID_RATIO*n+j]=e;
        if (s.e1>peak) return j+1;
    }
    return 0;
}

/* Counts are in doubles. Only fixed-size scalar state lives on the stack.
 * The verified Python caller supplies a distinct freshly allocated output buffer.
 */
__declspec(dllexport) int mp_curve_v1(
    int family, int path, const double *a, int parameter_count,
    double piso, double eiso, double p0, double measured, double b, double peak,
    int n, const double *iso_steps, int iso_count, const double *steps, int step_count,
    double *out, int output_count
) {
    if (family<CSUH || family>EB || path<ISO || path>CP || !a || !steps || !out ||
        n<5 || n>1000000 || step_count!=n-1 || output_count!=n*COLUMNS ||
        parameter_count!=((family==CSUH || family==EB) ? 8 : 5) ||
        !(piso>0 && piso<=p0 && eiso>0 && b>=0 && b<=1 && peak>0) ||
        (piso<p0 && (!iso_steps || iso_count!=n-1))) return 0;
    _clearfp();
    int length=integrate(family,path,a,piso,eiso,p0,measured,b,peak,n,iso_steps,steps,out);
    unsigned int flags=_clearfp();
    if (flags & (_SW_INVALID|_SW_ZERODIVIDE|_SW_OVERFLOW)) return 0;
    return length;
}
