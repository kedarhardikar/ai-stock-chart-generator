// The whole screen: saved chats on the left, the conversation on the right.

import ChatWindow from "./components/ChatWindow";
import ThreadSidebar from "./components/ThreadSidebar";
import { useChat } from "./useChat";

export default function App() {
  const chat = useChat();
  return (
    <div className="flex h-dvh bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <ThreadSidebar
        threads={chat.threads}
        activeId={chat.state.threadId}
        onNew={chat.newChat}
        onSelect={chat.openThread}
      />
      <ChatWindow
        state={chat.state}
        notice={chat.notice}
        llm={chat.llm}
        onSend={chat.send}
        onSummarize={chat.summarizeNow}
        onNew={chat.newChat}
      />
    </div>
  );
}
