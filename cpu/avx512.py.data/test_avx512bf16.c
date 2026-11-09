/*
 * test_avx512bf16.c - AVX-512 BF16 instruction tests
 *
 * Tests: vcvtne2ps2bf16, vdpbf16ps
 *
 * The instructions are emitted as raw bytes (mnemonic in the comment) so
 * that the file builds with older compilers and assemblers too.
 */

#include <stdio.h>
#include <stdint.h>
#include <string.h>

static uint16_t f32_to_bf16(float f)
{
	uint32_t u;

	memcpy(&u, &f, sizeof(u));
	return (uint16_t)(u >> 16);	/* exact for the values used here */
}

static int test_vcvtne2ps2bf16(void)
{
	float a[16] __attribute__((aligned(64)));
	float b[16] __attribute__((aligned(64)));
	uint16_t c[32] __attribute__((aligned(64)));
	int i;

	for (i = 0; i < 16; i++) {
		a[i] = (float)(i + 1);
		b[i] = (float)(-(i + 1)) * 0.5f;
	}
	memset(c, 0, sizeof(c));

	asm volatile(
		"vmovups (%0), %%zmm1\n\t"
		"vmovups (%1), %%zmm0\n\t"
		/* vcvtne2ps2bf16 %%zmm0, %%zmm1, %%zmm2 */
		".byte 0x62, 0xf2, 0x77, 0x48, 0x72, 0xd0\n\t"
		"vmovdqu16 %%zmm2, (%2)\n\t"
		:
		: "r"(a), "r"(b), "r"(c)
		: "memory"
	);

	/* zmm0 (b) fills the low 16 elements, zmm1 (a) the high 16. */
	for (i = 0; i < 16; i++) {
		if (c[i] != f32_to_bf16(b[i]) || c[16 + i] != f32_to_bf16(a[i])) {
			printf("FAIL avx512_bf16/vcvtne2ps2bf16: element %d: got 0x%04x/0x%04x, expected 0x%04x/0x%04x\n",
			       i, c[i], c[16 + i], f32_to_bf16(b[i]), f32_to_bf16(a[i]));
			return 1;
		}
	}
	printf("PASS avx512_bf16/vcvtne2ps2bf16: packed fp32 to bf16 conversion correct\n");
	return 0;
}

static int test_vdpbf16ps(void)
{
	uint16_t a[32] __attribute__((aligned(64)));
	uint16_t b[32] __attribute__((aligned(64)));
	float acc[16] __attribute__((aligned(64)));
	int i;

	for (i = 0; i < 32; i++) {
		a[i] = f32_to_bf16((float)(i % 4 + 1));
		b[i] = f32_to_bf16((float)(i % 3 + 1));
	}
	for (i = 0; i < 16; i++)
		acc[i] = 10.0f;

	asm volatile(
		"vmovdqu16 (%0), %%zmm1\n\t"
		"vmovdqu16 (%1), %%zmm0\n\t"
		"vmovups (%2), %%zmm2\n\t"
		/* vdpbf16ps %%zmm0, %%zmm1, %%zmm2 */
		".byte 0x62, 0xf2, 0x76, 0x48, 0x52, 0xd0\n\t"
		"vmovups %%zmm2, (%2)\n\t"
		:
		: "r"(a), "r"(b), "r"(acc)
		: "memory"
	);

	for (i = 0; i < 16; i++) {
		float expected = 10.0f
			+ (float)((2 * i) % 4 + 1) * (float)((2 * i) % 3 + 1)
			+ (float)((2 * i + 1) % 4 + 1) * (float)((2 * i + 1) % 3 + 1);

		if (acc[i] != expected) {
			printf("FAIL avx512_bf16/vdpbf16ps: element %d = %f, expected %f\n",
			       i, acc[i], expected);
			return 1;
		}
	}
	printf("PASS avx512_bf16/vdpbf16ps: bf16 pair dot product accumulate correct\n");
	return 0;
}

int test_avx512bf16_all(void)
{
	int total = 0, passed = 0, failed = 0;

	total++; if (test_vcvtne2ps2bf16() == 0) passed++; else failed++;
	total++; if (test_vdpbf16ps() == 0) passed++; else failed++;

	printf("\n=== avx512_bf16: %d tests, %d passed, %d failed ===\n",
	       total, passed, failed);
	return failed > 0 ? 1 : 0;
}
