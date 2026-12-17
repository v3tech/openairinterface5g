#include <assert.h>
#include <stddef.h>

int use_v3(unsigned xcr0, int supported, const char *mode);

int main(void)
{
  assert(!use_v3(0, 1, NULL));
  assert(!use_v3(2, 1, NULL));
  assert(!use_v3(4, 1, NULL));
  assert(!use_v3(6, 0, NULL));
  assert(!use_v3(6, 1, "base"));
  assert(!use_v3(6, 1, "invalid"));
  assert(use_v3(6, 1, "v3"));
  assert(use_v3(6, 1, NULL));
  return 0;
}
