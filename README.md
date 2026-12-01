# 矿场巡检系统后端 (Mine Inspection Backend)

基于 Python FastAPI 和 PostgreSQL 构建的矿山巡检系统后端服务，支持风险点数据的增删改查，并集成了 DeepSeek 大模型进行智能风险评估。

## 🛠️ 技术栈
- **Web 框架**：FastAPI + Uvicorn
- **数据库**：PostgreSQL (Docker 部署)
- **AI 模型**：DeepSeek API
- **其他**：psycopg2, python-dotenv, OpenAI SDK

## 🚀 核心功能
1. **风险点管理**：支持新增风险点、获取风险点列表。
2. **AI 智能评估**：根据风险点的严重程度和状态，调用大模型自动生成包含“风险等级、变化趋势、建议措施”的专业报告。
3. **数据库缓存机制**：生成过的 AI 报告会自动存入数据库，同一风险点再次请求时直接读取缓存，节省 API 开销并提升响应速度。

## 📦 快速启动

### 1. 配置环境变量
在项目根目录创建 `.env` 文件，并填入你的 DeepSeek API Key：
```env
DEEPSEEK_API_KEY=sk-你的真实Key