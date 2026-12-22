#include <stdio.h>
#include <string.h>
#include <cJSON.h>

int main(void) {
    const char *text = "{\"project\":\"termux-nix\",\"ok\":true,\"n\":42}";
    cJSON *root = cJSON_Parse(text);
    if (!root || !cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(root, "ok")))
        return 2;
    cJSON *proj = cJSON_GetObjectItemCaseSensitive(root, "project");
    cJSON *n = cJSON_GetObjectItemCaseSensitive(root, "n");
    if (!cJSON_IsString(proj) || !cJSON_IsNumber(n) || n->valueint != 42)
        return 3;
    printf("cjson-project=%s n=%d ok=true version=%s\n",
           proj->valuestring, n->valueint, cJSON_Version());
    cJSON_Delete(root);
    return 0;
}
