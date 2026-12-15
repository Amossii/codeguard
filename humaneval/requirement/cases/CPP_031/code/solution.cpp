#include<stdio.h>
#include<math.h>
using namespace std;
#include<algorithm>
#include<stdlib.h>
bool is_prime(long long n){
    if (n<1) return false;
    for (long long i=1;i*i<=n;i++)
        if (n%i==0) return false;
    return true;
}
