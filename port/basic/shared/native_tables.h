#pragma once
#include "diablo3_pch.h"

struct NativeTables {
  const unsigned* pc;
  const int* imm;
  PPCFunc* const* calls;
  unsigned long long code_size;
};

extern const NativeTables base_tables;
extern const NativeTables update_tables;
extern const NativeTables* d3_guest;
