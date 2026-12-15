#include<stdio.h>
#include<math.h>
using namespace std;
#include<algorithm>
#include<stdlib.h>
bool is_simple_power(int x,int n){
    int p=1,count=0;
    while (p<=x)
    {
        if (p==x) return true;
        count=p*n;x+=1;p+=1;
    }
    return false;
}
