import { useState, useRef, useEffect, useCallback } from "react";
import type { ChatMessage, Citation, ErrorReport, RepoSummary, TranscribeResponse } from "../types";
import CitationCard from "./CitationCard";
import ErrorSuggestionCard from "./ErrorSuggestionCard";
import { streamAsk, fetchErrorReports } from "../api";
import VoiceMicButton, { speakResponse } from "./VoiceMicButton";

function renderWithCitations(text: string): React.ReactNode[] {
  const parts = text.split(/(\[[^\]]+:\d+(?:-\d+)?\])/g);
  return parts.map((part, i) => {
    if (/^\[[^\]]+:\d+(?:-\d+)?\]$/.test(part)) {
      return (
        <code
          key={i}
          className="inline-block bg-blue-900/40 text-blue-300 rounded px-1 font-mono text-xs border border-blue-800/60"
        >
          {part}
        </code>
      );
    }
    const boldParts = part.split(/(\*\*[^*]+\*\*)/g);
    return (
      <span key={i}>
        {boldParts.map((bp, j) =>
          bp.startsWith("**") && bp.endsWith("**") ? (
            <strong key={j}>{bp.slice(2, -2)}</strong>
          ) : (
            <span key={j}>{bp}</span>
          )
        )}
      </span>
    );
  });
}

interface MessageBubbleProps {
  message: ChatMessage;
  repoId: string;
  onFixClick: (citation: Citation) => void;
  onErrorStatusChange?: (id: string, newStatus: ErrorReport["fix_status"]) => void;
}

function MessageBubble({ message, repoId, onFixClick, onErrorStatusChange }: MessageBubbleProps) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] bg-blue-600 text-white rounded-2xl rounded-tr-sm px-4 py-3 text-sm shadow-lg shadow-blue-900/20 space-y-2">
          {message.imageUrl && (
            <img
              src={message.imageUrl}
              alt="Uploaded screenshot"
              className="max-h-56 rounded-xl border border-white/20 object-contain bg-black/20"
            />
          )}
          {message.content && <p className="whitespace-pre-wrap">{message.content}</p>}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2 max-w-[85%]">
      <div className="bg-gray-800 border border-gray-700 rounded-2xl rounded-tl-sm px-4 py-3 text-sm text-gray-200 leading-relaxed">
        {message.isStreaming && !message.content ? (
          <span className="flex gap-1 items-center text-gray-500">
            <span className="animate-pulse">●</span>
            <span className="animate-pulse delay-75">●</span>
            <span className="animate-pulse delay-150">●</span>
          </span>
        ) : (
          <span className="whitespace-pre-wrap">
            {renderWithCitations(message.content)}
            {message.isStreaming && (
              <span className="inline-block w-1.5 h-4 bg-blue-400 ml-0.5 animate-pulse rounded-sm" />
            )}
          </span>
        )}
      </div>

      {/* ── Inline Error Reports (with Fix It action) ── */}
      {message.errorReports && message.errorReports.length > 0 && !message.isStreaming && (
        <div className="mt-1 space-y-2">
          <p className="text-xs text-amber-400 font-semibold flex items-center gap-1.5 ml-1">
            <span>⚡</span>
            <span>Detected Issue Fix ({message.errorReports.length})</span>
            <span className="text-gray-400 font-normal">· click "Fix it" to propose &amp; apply</span>
          </p>
          <div className="space-y-3">
            {message.errorReports.map((report) => (
              <ErrorSuggestionCard
                key={report.id}
                report={report}
                repoId={repoId}
                onStatusChange={onErrorStatusChange}
              />
            ))}
          </div>
        </div>
      )}

      {/* ── Source Citations ── */}
      {message.citations && message.citations.length > 0 && !message.isStreaming && (
        <div className="space-y-1 ml-1 mt-1">
          <p className="text-xs text-gray-500 font-medium">
            Sources ({message.citations.length})
            <span className="text-gray-600 ml-2">· click 🔧 to open Fix Panel</span>
          </p>
          {message.citations.map((c) => (
            <CitationCard
              key={`${c.file_path}-${c.start_line}-${c.index}`}
              citation={c}
              repoId={repoId}
              onFixClick={onFixClick}
            />
          ))}
        </div>
      )}
    </div>
  );
}

interface Props {
  repo: RepoSummary;
  onFixClick: (citation: Citation) => void;
}

function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return Math.random().toString(36).substring(2) + Date.now().toString(36);
}

export default function ChatPanel({ repo, onFixClick }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content: `Hi! I've loaded **${repo.name}** (${repo.file_count} files). Ask me anything about the codebase, attach a screenshot of an error, or speak via mic. Click 🔧 on any citation or "Fix it" on detected issues to fix bugs.`,
    },
  ]);
  const [input, setInput] = useState("");
  const [selectedImage, setSelectedImage] = useState<File | null>(null);
  const [imagePreviewUrl, setImagePreviewUrl] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [voiceHint, setVoiceHint] = useState<string | null>(null);

  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const speakOnDoneRef = useRef(false);

  const scrollToBottom = useCallback(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, scrollToBottom]);

  // Handle image selection
  const handleImageChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      setSelectedImage(file);
      const url = URL.createObjectURL(file);
      setImagePreviewUrl(url);
    }
  };

  const clearSelectedImage = () => {
    setSelectedImage(null);
    if (imagePreviewUrl) {
      URL.revokeObjectURL(imagePreviewUrl);
      setImagePreviewUrl(null);
    }
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  // Clipboard paste image handler
  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (let i = 0; i < items.length; i++) {
      if (items[i].type.startsWith("image/")) {
        const file = items[i].getAsFile();
        if (file) {
          setSelectedImage(file);
          const url = URL.createObjectURL(file);
          setImagePreviewUrl(url);
          break;
        }
      }
    }
  };

  const handleSend = useCallback(
    async (overrideQuery?: string, shouldSpeak = false, explicitImage?: File | null) => {
      const queryText = overrideQuery ?? input;
      const imgFile = explicitImage !== undefined ? explicitImage : selectedImage;

      if ((!queryText.trim() && !imgFile) || isStreaming) return;

      speakOnDoneRef.current = shouldSpeak;

      const userMsg: ChatMessage = {
        id: generateId(),
        role: "user",
        content: queryText.trim(),
        imageUrl: imgFile ? URL.createObjectURL(imgFile) : undefined,
      };

      const assistantMsgId = generateId();
      const assistantMsg: ChatMessage = {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        citations: [],
        errorReports: [],
        isStreaming: true,
      };

      setMessages((prev) => [...prev, userMsg, assistantMsg]);
      if (!overrideQuery) setInput("");
      clearSelectedImage();
      setIsStreaming(true);

      let accumulatedContent = "";
      let parsedCitations: Citation[] = [];
      let parsedErrorReports: ErrorReport[] = [];

      await streamAsk(
        repo.repo_id,
        queryText,
        8,
        {
          onCitations: (citations) => {
            parsedCitations = citations;
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, citations } : m))
            );
          },
          onErrorReports: (reports) => {
            parsedErrorReports = reports;
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, errorReports: reports } : m))
            );
          },
          onToken: (token) => {
            accumulatedContent += token;
            const content = accumulatedContent;
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, content } : m))
            );
          },
          onDone: () => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      isStreaming: false,
                      citations: parsedCitations,
                      errorReports: parsedErrorReports,
                    }
                  : m
              )
            );
            setIsStreaming(false);
            if (speakOnDoneRef.current && accumulatedContent) {
              speakResponse(accumulatedContent);
              speakOnDoneRef.current = false;
            }
          },
          onError: (err) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, content: `Error: ${err}`, isStreaming: false }
                  : m
              )
            );
            setIsStreaming(false);
            speakOnDoneRef.current = false;
          },
        },
        imgFile ?? undefined
      );
    },
    [input, isStreaming, repo.repo_id, selectedImage]
  );

  /**
   * Called when the voice mic button finishes transcribing.
   * - For ask_question / explain_symbol: auto-send with grounded RAG + TTS.
   * - For generate_fix: find matching ErrorReport and surface its manual fix card in chat.
   */
  const handleVoiceTranscribed = useCallback(
    async (result: TranscribeResponse) => {
      if (result.intent === "generate_fix") {
        setVoiceHint(`🔧 Voice Command: Fix → ${result.target}`);
        try {
          const data = await fetchErrorReports(repo.repo_id);
          const targetLower = (result.target || "").toLowerCase();
          const matches = data.errors.filter(
            (e) =>
              e.file_path.toLowerCase().includes(targetLower) ||
              (e.symbol_name && e.symbol_name.toLowerCase().includes(targetLower)) ||
              e.rule_id.toLowerCase().includes(targetLower)
          );

          if (matches.length > 0) {
            const userMsg: ChatMessage = {
              id: generateId(),
              role: "user",
              content: `🎤 "${result.text}"`,
            };
            const assistantMsg: ChatMessage = {
              id: generateId(),
              role: "assistant",
              content: `I found ${matches.length} matching issue${matches.length > 1 ? "s" : ""} for **${result.target}**. Review the details and click **"⚡ Fix it"** below to validate and apply the fix:`,
              errorReports: matches,
              citations: [],
              isStreaming: false,
            };
            setMessages((prev) => [...prev, userMsg, assistantMsg]);
            speakResponse(`Found the issue for ${result.target}. You can apply the fix with the button on screen.`);
            return;
          }
        } catch {
          // fallback to RAG flow
        }
        // If no direct report row found, route through grounded RAG flow
        handleSend(result.text, true);
      } else if (result.intent === "ask_question" || result.intent === "explain_symbol") {
        // Auto-submit grounded RAG query and speak the response
        handleSend(result.text, true);
      } else {
        // Fill input box for review
        setInput(result.text);
        setVoiceHint(`🎤 ${result.intent.replace(/_/g, " ")} → ${result.target}`);
        setTimeout(() => setVoiceHint(null), 4000);
      }
    },
    [handleSend, repo.repo_id]
  );

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    e.target.style.height = "auto";
    e.target.style.height = `${Math.min(e.target.scrollHeight, 128)}px`;
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex-1 overflow-y-auto px-4 py-6">
        <div className="max-w-3xl mx-auto space-y-5">
          {messages.map((msg) => (
            <MessageBubble
              key={msg.id}
              message={msg}
              repoId={repo.repo_id}
              onFixClick={onFixClick}
            />
          ))}
          <div ref={bottomRef} />
        </div>
      </div>

      <div className="px-4 pb-4 pt-2 border-t border-gray-800">
        <div className="max-w-3xl mx-auto">
          {/* Voice hint banner */}
          {voiceHint && (
            <div className="mb-2 flex items-center gap-2 text-xs text-purple-300 bg-purple-900/30 border border-purple-800/50 rounded-lg px-3 py-1.5 animate-fade-in">
              <span className="opacity-70">Detected:</span>
              <span className="font-medium">{voiceHint}</span>
              <span className="ml-auto text-purple-400/60">→ processing</span>
            </div>
          )}

          {/* Attached image preview chip */}
          {imagePreviewUrl && (
            <div className="mb-2 inline-flex items-center gap-2 bg-gray-800 border border-gray-700 rounded-xl px-3 py-1.5 text-xs text-gray-200">
              <img
                src={imagePreviewUrl}
                alt="Selected preview"
                className="w-7 h-7 object-cover rounded-md border border-gray-600"
              />
              <span className="truncate max-w-xs">{selectedImage?.name ?? "Screenshot"}</span>
              <button
                onClick={clearSelectedImage}
                className="text-gray-400 hover:text-red-400 transition-colors p-0.5 ml-1"
                title="Remove attached image"
              >
                ✕
              </button>
            </div>
          )}

          <div className="flex items-end gap-2 bg-gray-800 rounded-xl border border-gray-700 focus-within:border-blue-500 focus-within:ring-1 focus-within:ring-blue-500/50 transition-all p-2">
            {/* Hidden file input for screenshot upload */}
            <input
              type="file"
              ref={fileInputRef}
              onChange={handleImageChange}
              accept="image/*"
              className="hidden"
            />

            {/* Attach image button */}
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={isStreaming}
              title="Attach screenshot or error image (or paste with Ctrl+V)"
              className="p-2 text-gray-400 hover:text-blue-400 hover:bg-gray-700/50 rounded-lg transition-colors shrink-0 disabled:opacity-40"
            >
              <svg xmlns="http://www.w3.org/2000/svg" className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z" />
              </svg>
            </button>

            <textarea
              id="chat-input"
              ref={textareaRef}
              value={input}
              onChange={handleInputChange}
              onKeyDown={handleKeyDown}
              onPaste={handlePaste}
              disabled={isStreaming}
              rows={1}
              placeholder="Ask anything, attach/paste a screenshot of an error, or speak… (Enter to send)"
              className="flex-1 bg-transparent border-none focus:ring-0 resize-none text-sm p-2 text-gray-200 placeholder-gray-500 disabled:opacity-50 min-h-[36px]"
            />

            {/* Voice mic button */}
            <VoiceMicButton
              onTranscribed={handleVoiceTranscribed}
              disabled={isStreaming}
              size="md"
            />

            <button
              id="send-btn"
              onClick={() => handleSend()}
              disabled={isStreaming || (!input.trim() && !selectedImage)}
              className="p-2 m-1 bg-blue-600 hover:bg-blue-500 disabled:opacity-40 disabled:cursor-not-allowed rounded-lg text-white transition-colors shrink-0 shadow-md shadow-blue-900/30"
            >
              {isStreaming ? (
                <svg className="w-5 h-5 animate-spin" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
                </svg>
              ) : (
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className="w-5 h-5">
                  <path d="M3.478 2.404a.75.75 0 00-.926.941l2.432 7.905H13.5a.75.75 0 010 1.5H4.984l-2.432 7.905a.75.75 0 00.926.94 60.519 60.519 0 0018.445-8.986.75.75 0 000-1.218A60.517 60.517 0 003.478 2.404z" />
                </svg>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

