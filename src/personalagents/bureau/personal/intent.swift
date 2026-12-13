import Foundation
import FoundationModels

// A closed set of read-only tasks. Authentication, approvals and changes have no model route.
@Generable
struct Plan {
    @Guide(description: "Where the answer comes from. Work means engineering priorities or GitHub. Continue refers to the previous result.", .anyOf(["work", "billing", "inbox", "notes", "continue"]))
    var source: String
    @Guide(description: "What to deliver. Choose prioritize unless the user requests another output.", .anyOf(["prioritize", "explain", "draft", "checklist", "tests", "next", "links", "shorten", "changes"]))
    var output: String
    @Guide(description: "Narrow a work queue only if requested. Reviews means incoming reviews. Builds means failing CI.", .anyOf(["all", "reviews", "assigned", "builds", "conflicts", "pulls", "issues"]))
    var scope: String
    @Guide(description: "An exact project or feature name quoted from the message for a work search, otherwise an empty string. Never use dates or generic words.")
    var topic: String
}

guard case .available = SystemLanguageModel.default.availability else { exit(2) }
let session = LanguageModelSession(model: SystemLanguageModel.default, instructions: """
    Interpret a short phone message. The previous subject is context only. A new explicit subject
    replaces it. A request to revise, expand or act on the last answer uses continue.
    Work includes open development tasks, what to ship or fix, pull requests and daily work planning.
    A meeting, a person or an unspecified personal project uses notes. Money owed uses billing.
    Choose the requested deliverable even when the source is continue. Never invent a topic.
    """)
do {
    let input = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
    let response = try await session.respond(to: input, generating: Plan.self, options: GenerationOptions(sampling: .greedy))
    FileHandle.standardOutput.write(Data(response.content.generatedContent.jsonString.utf8))
} catch {
    exit(1)
}
