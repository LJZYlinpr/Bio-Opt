# R02 R2 独立修复批

不回填原批、历史留出、Paul 或 PBMC。主问题与实现边界在 AU.md。reproducer.log 为原 1dd776fc… 的确定性反例。冻结本体 d4a6db98…，独立调用者 facc4e9e… 未在开发端执行。

第一次且唯一正式开发 trial 位于 dev/initial/campaign/attempt-00001。完整进程含导入、合成输入、计算、检查与写出。原生/修复中位秒为 18.796/5.925，4/4 更快，同轮比值中位 3.120。AO 结论 review / confirm_on_independent_workload，无自动接受。监控记录含 partial_exited、partial_io、partial_memory 等旗标，CPU-only 无 GPU 观测，内存与 I/O 记录不能看作完整峰值。条件为本机、固定版本和单线程，结果只对本开发输入成立。

FC 四场景两种子 16 对全部相等。小例和边界未呈现稳定筛查收益，normal、stress 通过筛查，数据来自另一计时口径，不与主试混合。原始 AU 未填 14 项，独立补审 au-complete 同哈希 14/14。该阶段的冻结开发运行器只自动记录原版命中，可另查 trace.log 的候选实际命中与原生委派。检索命中不变部分复用等通用机制，未据此移用速度。

重放入口为 source env.sh 后分别以 PYTHONHASHSEED=42 执行 engine/strict_phase.py dev/initial 新结果.json fc，以 17 执行同程序 trial。归档 strict.sh 的运行目标 staged 指向本地同源完整开发回执，NFS 镜像在 dev/initial。已有文件均不覆盖。

分相复放已完成。FC 用哈希种子 42，共 8 组、56 份旧摘要；trial 用 17，共 1 组、8 份旧摘要。全部通过原摘要回查和严格编码逐字节核对。见 strict-fc.json、strict-trial.json 与 verify.log。verify.py 在本地工作目录使用 staged 指向已完成的回执，复算时也可在独立副本中让 staged 指向已归档的 dev/initial。
