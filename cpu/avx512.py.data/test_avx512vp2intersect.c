/*
 * test_avx512vp2intersect.c - AVX-512 VP2INTERSECT instruction tests
 *
 * Tests: vp2intersectd, vp2intersectq
 *
 * The instructions are emitted as raw bytes (mnemonic in the comment) so
 * that the file builds with older compilers and assemblers too.
 */

#include <stdio.h>
#include <stdint.h>

static int test_vp2intersectd(void)
{
	uint32_t a[16] __attribute__((aligned(64)));
	uint32_t b[16] __attribute__((aligned(64)));
	uint32_t k2, k3;
	int i;

	for (i = 0; i < 16; i++) {
		a[i] = i;		/* 0..15 */
		b[i] = 2 * i;		/* 0, 2, ..., 30 */
	}

	asm volatile(
		"vmovdqu32 (%2), %%zmm0\n\t"
		"vmovdqu32 (%3), %%zmm1\n\t"
		/* vp2intersectd %%zmm1, %%zmm0, %%k2 (writes k2 and k3) */
		".byte 0x62, 0xf2, 0x7f, 0x48, 0x68, 0xd1\n\t"
		"kmovw %%k2, %0\n\t"
		"kmovw %%k3, %1\n\t"
		: "=r"(k2), "=r"(k3)
		: "r"(a), "r"(b)
		: "k2", "k3", "memory"
	);

	/* k2: elements of a found in b (even values); k3: elements of b found in a. */
	if (k2 != 0x5555 || k3 != 0x00ff) {
		printf("FAIL avx512_vp2intersect/vp2intersectd: k2=0x%04x k3=0x%04x, expected 0x5555 0x00ff\n",
		       k2, k3);
		return 1;
	}
	printf("PASS avx512_vp2intersect/vp2intersectd: dword intersection masks correct\n");
	return 0;
}

static int test_vp2intersectq(void)
{
	uint64_t a[8] __attribute__((aligned(64)));
	uint64_t b[8] __attribute__((aligned(64)));
	uint32_t k2, k3;
	int i;

	for (i = 0; i < 8; i++) {
		a[i] = i;		/* 0..7 */
		b[i] = 3 * i;		/* 0, 3, ..., 21 */
	}

	asm volatile(
		"vmovdqu64 (%2), %%zmm0\n\t"
		"vmovdqu64 (%3), %%zmm1\n\t"
		/* vp2intersectq %%zmm1, %%zmm0, %%k2 (writes k2 and k3) */
		".byte 0x62, 0xf2, 0xff, 0x48, 0x68, 0xd1\n\t"
		"kmovw %%k2, %0\n\t"
		"kmovw %%k3, %1\n\t"
		: "=r"(k2), "=r"(k3)
		: "r"(a), "r"(b)
		: "k2", "k3", "memory"
	);

	/* a values 0, 3, 6 are in b (bits 0, 3, 6); b[0..2] = 0, 3, 6 are in a. */
	if ((k2 & 0xff) != 0x49 || (k3 & 0xff) != 0x07) {
		printf("FAIL avx512_vp2intersect/vp2intersectq: k2=0x%02x k3=0x%02x, expected 0x49 0x07\n",
		       k2 & 0xff, k3 & 0xff);
		return 1;
	}
	printf("PASS avx512_vp2intersect/vp2intersectq: qword intersection masks correct\n");
	return 0;
}

int test_avx512vp2intersect_all(void)
{
	int total = 0, passed = 0, failed = 0;

	total++; if (test_vp2intersectd() == 0) passed++; else failed++;
	total++; if (test_vp2intersectq() == 0) passed++; else failed++;

	printf("\n=== avx512_vp2intersect: %d tests, %d passed, %d failed ===\n",
	       total, passed, failed);
	return failed > 0 ? 1 : 0;
}
