// Use only sentence models already available on this Mac.
#import <Foundation/Foundation.h>
#import <NaturalLanguage/NaturalLanguage.h>
#include <math.h>

int encode(const char *text, int chinese, float *out, int capacity) {
    @autoreleasepool {
        @try {
            static NLEmbedding *zh, *en;
            static dispatch_once_t once;
            dispatch_once(&once, ^{
                zh = [NLEmbedding sentenceEmbeddingForLanguage:@"zh-Hans"];
                en = [NLEmbedding sentenceEmbeddingForLanguage:@"en"];
            });
            NLEmbedding *model = chinese ? zh : en;
            int n = (int)model.dimension;
            if (!n || n > capacity) return 0;
            @synchronized(model) {
                if (![model getVector:out forString:[NSString stringWithUTF8String:text]]) return 0;
            }
            double norm = 0;
            for (int i = 0; i < n; i++) norm += out[i] * out[i];
            if (!(norm > 0)) return 0;
            float scale = 1.0 / sqrt(norm);
            for (int i = 0; i < n; i++) out[i] *= scale;
            return n;
        } @catch (NSException *exception) { return 0; }
    }
}

double similarity(const float *x, const float *y, int n) {
    double dot = 0;
    for (int i = 0; i < n; i++) dot += x[i] * y[i];
    return dot;
}

void accumulate(float *sum, const float *x, int n) {
    for (int i = 0; i < n; i++) sum[i] += x[i];
}
