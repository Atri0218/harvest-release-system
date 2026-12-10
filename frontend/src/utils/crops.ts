export interface CropOption {
  code: string
  name: string
}

export const CROPS: CropOption[] = [
  { code: 'CUCUMBER', name: '黄瓜' },
  { code: 'TOMATO', name: '番茄' },
  { code: 'PEPPER', name: '辣椒' },
  { code: 'EGGPLANT', name: '茄子' },
  { code: 'LETTUCE', name: '生菜' },
  { code: 'SPINACH', name: '菠菜' },
  { code: 'PAKCHOI', name: '小白菜' },
  { code: 'CABBAGE', name: '甘蓝' },
  { code: 'BROCCOLI', name: '西兰花' },
  { code: 'CAULIFLOWER', name: '花椰菜' },
  { code: 'CELERY', name: '芹菜' },
  { code: 'CHIVES', name: '韭菜' },
  { code: 'COWPEA', name: '豇豆' },
  { code: 'ZUCCHINI', name: '西葫芦' },
  { code: 'RADISH', name: '萝卜' },
  { code: 'CARROT', name: '胡萝卜' },
  { code: 'ONION', name: '洋葱' },
  { code: 'GARLIC', name: '大蒜' },
  { code: 'OKRA', name: '秋葵' },
  { code: 'STRAWBERRY', name: '草莓' },
  { code: 'WATERMELON', name: '西瓜' },
  { code: 'MELON', name: '甜瓜' },
]

const NAME_BY_CODE = new Map(CROPS.map((item) => [item.code, item.name]))

export function cropName(code?: string | null): string {
  if (!code) return '—'
  return NAME_BY_CODE.get(code.trim().toUpperCase()) || code
}

export function cropCode(name?: string | null): string | undefined {
  if (!name) return undefined
  const target = name.trim()
  return CROPS.find((item) => item.name === target)?.code
}

export function cropOptionsFor(codes: string[]): CropOption[] {
  return codes.map((code) => ({ code, name: cropName(code) }))
}

export const CROP_OPTIONS = CROPS
