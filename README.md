# Linux 双源 Modbus 边缘网关

C++17 网关并行轮询虚拟串口和 TCP 模拟从站。通过浏览器调节温湿度，观察告警，暂停接收后验证本地缓存和按序补传。项目为 AI 辅助开发的本地软件实验。

![监控界面](docs/dashboard.png)

[查看浏览器演示视频](docs/live-demo.mp4) · [查看集成测试记录](results/verification.log)

## 数据路径

```mermaid
flowchart LR
  A[FreeRTOS 虚拟串口] -->|RTU| C[C++ 双线程采集]
  B[TCP 模拟设备] -->|TCP| C
  C --> D[(SQLite WAL)]
  D --> E[MQTT QoS 1]
  E --> F[接收端提交并去重]
  F -->|业务 ACK| D
```

- [C++ 网关](gateway/live.cpp) 为两个采集线程分别创建 libmodbus 上下文。共享数据库访问串行化，先提交采样，再按最小待确认 ID 发送。每次只允许一条在途，800 ms 未收到匹配回执就重新发送。
- [模拟接收端和面板](live.py) 以 ID 去重，落库后回复 ACK。相同 ID 不同内容拒绝确认。单次演示运行中可重启网关进程并恢复积压，结束整个演示将清理临时数据库。
- [TCP 从站](gateway/device.cpp) 生成递增的模拟温度。RTU 侧内置[配套终端](https://github.com/zxh123456-source/freertos-climate-node)的 POSIX 子集，独立运行无需另一仓库。没有真实 RS485 或 ARM 板卡测试。

## 启动与测试

Ubuntu 24.04，Python 3.12，SQLite 3.42+。在仓库根目录执行，端口 21884、25142 和 8765 需空闲。演示与回归分开运行。

```bash
sudo apt-get install gcc g++ python3 libmodbus-dev libsqlite3-dev libmosquitto-dev mosquitto mosquitto-clients
bash verify.sh
bash start-demo.sh
```

浏览器打开 http://127.0.0.1:8765/ 。点击高温，再回落至 29°C，观察风扇维持开启。暂停接收几秒后恢复，核对积压回落。按 Ctrl+C 退出。已配置 WSL Ubuntu 的 Windows 用户也可双击 start-demo.cmd。

## 测试边界

一次回归中核对了 94 条双源记录，包括重启前的 10 条积压。采样数随运行时间变化，验收按两端记录逐条比对。覆盖坏 CRC、非法地址、分片恢复、丢失首个 ACK、TCP 从站与 MQTT 服务重启。测试使用本机回环地址及单个网关的 ID 空间。已确认记录暂留在数据库中，未做长期归档。

## 来源与依赖

[MQMGateway](https://github.com/BlackZork/mqmgateway) 用作早期方案参考和对照基线。本仓库运行入口直接使用 libmodbus、libmosquitto 和 SQLite，未打包该上游服务。包含 [FreeRTOS Kernel V11.2.0](https://github.com/FreeRTOS/FreeRTOS-Kernel/tree/V11.2.0) 的运行子集与 [MIT 许可](upstream/FreeRTOS-Kernel-11.2.0/LICENSE.md)。
