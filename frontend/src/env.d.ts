/// <reference types="vite/client" />

// 不写 `declare module '*.vue'`：vue-tsc 能直接解析单文件组件的真实类型，
// 加了 shim 反而会把所有 .vue 导入退化成 any，props/emit 检查全部失效。
