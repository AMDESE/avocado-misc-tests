/*
 * test_avx512fp16.c - AVX-512 FP16 instruction tests
 *
 * Tests: vaddph, vmulph, vfmadd231ph, vcvtph2psx
 *
 * The instructions are emitted as raw bytes (mnemonic in the comment) so
 * that the file builds with older compilers and assemblers too.
 */

#include <stdio.h>
#include <stdint.h>

/* IEEE 754 half precision of a small non-negative integer (exact up to 2048). */
static uint16_t int_to_fp16(unsigned int n)
{
	unsigned int e = 0;

	if (n == 0)
		return 0;
	while ((n >> (e + 1)) != 0)
		e++;
	return (uint16_t)(((e + 15) << 10) | (((n - (1u << e)) << 10) >> e));
}

static int run_ph_op(const char *name, int op, unsigned int (*expect)(int))
{
	uint16_t a[32] __attribute__((aligned(64)));
	uint16_t b[32] __attribute__((aligned(64)));
	uint16_t c[32] __attribute__((aligned(64)));
	int i;

	for (i = 0; i < 32; i++) {
		a[i] = int_to_fp16(i % 8);
		b[i] = int_to_fp16(2);
		c[i] = int_to_fp16(1);
	}

	if (op == 0)
		asm volatile(
			"vmovdqu16 (%0), %%zmm1\n\t"
			"vmovdqu16 (%1), %%zmm0\n\t"
			"vmovdqu16 (%2), %%zmm2\n\t"
			/* vaddph %%zmm0, %%zmm1, %%zmm2 */
			".byte 0x62, 0xf5, 0x74, 0x48, 0x58, 0xd0\n\t"
			"vmovdqu16 %%zmm2, (%2)\n\t"
			: : "r"(a), "r"(b), "r"(c) : "memory");
	else if (op == 1)
		asm volatile(
			"vmovdqu16 (%0), %%zmm1\n\t"
			"vmovdqu16 (%1), %%zmm0\n\t"
			"vmovdqu16 (%2), %%zmm2\n\t"
			/* vmulph %%zmm0, %%zmm1, %%zmm2 */
			".byte 0x62, 0xf5, 0x74, 0x48, 0x59, 0xd0\n\t"
			"vmovdqu16 %%zmm2, (%2)\n\t"
			: : "r"(a), "r"(b), "r"(c) : "memory");
	else
		asm volatile(
			"vmovdqu16 (%0), %%zmm1\n\t"
			"vmovdqu16 (%1), %%zmm0\n\t"
			"vmovdqu16 (%2), %%zmm2\n\t"
			/* vfmadd231ph %%zmm0, %%zmm1, %%zmm2 */
			".byte 0x62, 0xf6, 0x75, 0x48, 0xb8, 0xd0\n\t"
			"vmovdqu16 %%zmm2, (%2)\n\t"
			: : "r"(a), "r"(b), "r"(c) : "memory");

	for (i = 0; i < 32; i++) {
		uint16_t expected = int_to_fp16(expect(i));

		if (c[i] != expected) {
			printf("FAIL avx512_fp16/%s: element %d = 0x%04x, expected 0x%04x\n",
			       name, i, c[i], expected);
			return 1;
		}
	}
	return 0;
}

static unsigned int add_expect(int i) { return i % 8 + 2; }
static unsigned int mul_expect(int i) { return (i % 8) * 2; }
static unsigned int fma_expect(int i) { return (i % 8) * 2 + 1; }

static int test_vaddph(void)
{
	if (run_ph_op("vaddph", 0, add_expect))
		return 1;
	printf("PASS avx512_fp16/vaddph: packed fp16 add correct\n");
	return 0;
}

static int test_vmulph(void)
{
	if (run_ph_op("vmulph", 1, mul_expect))
		return 1;
	printf("PASS avx512_fp16/vmulph: packed fp16 multiply correct\n");
	return 0;
}

static int test_vfmadd231ph(void)
{
	if (run_ph_op("vfmadd231ph", 2, fma_expect))
		return 1;
	printf("PASS avx512_fp16/vfmadd231ph: packed fp16 fused multiply-add correct\n");
	return 0;
}

static int test_vcvtph2psx(void)
{
	uint16_t a[16] __attribute__((aligned(32)));
	float c[16] __attribute__((aligned(64)));
	int i;

	for (i = 0; i < 16; i++) {
		a[i] = int_to_fp16(i * 3);
		c[i] = -1.0f;
	}

	asm volatile(
		"vmovdqu (%0), %%ymm0\n\t"
		/* vcvtph2psx %%ymm0, %%zmm2 */
		".byte 0x62, 0xf6, 0x7d, 0x48, 0x13, 0xd0\n\t"
		"vmovups %%zmm2, (%1)\n\t"
		:
		: "r"(a), "r"(c)
		: "memory"
	);

	for (i = 0; i < 16; i++) {
		if (c[i] != (float)(i * 3)) {
			printf("FAIL avx512_fp16/vcvtph2psx: element %d = %f, expected %f\n",
			       i, c[i], (float)(i * 3));
			return 1;
		}
	}
	printf("PASS avx512_fp16/vcvtph2psx: fp16 to fp32 conversion correct\n");
	return 0;
}

int test_avx512fp16_all(void)
{
	int total = 0, passed = 0, failed = 0;

	total++; if (test_vaddph() == 0) passed++; else failed++;
	total++; if (test_vmulph() == 0) passed++; else failed++;
	total++; if (test_vfmadd231ph() == 0) passed++; else failed++;
	total++; if (test_vcvtph2psx() == 0) passed++; else failed++;

	printf("\n=== avx512_fp16: %d tests, %d passed, %d failed ===\n",
	       total, passed, failed);
	return failed > 0 ? 1 : 0;
}
