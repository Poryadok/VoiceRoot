package voice.backend.auth.authoritysource;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import org.junit.jupiter.api.Test;

class AuthSourceStateParityTest {
  @SuppressWarnings("unchecked")
  @Test void grantsMustMatchIdentityEnvironmentAndExactAuthorizationSource()throws Exception {
    var raw=Files.readAllBytes(Path.of("../pkg/authoritysource/testdata/auth-state-v1.json"));
    for(String field:List.of("environment_id","authorization_request_id")) {
      Map<String,Object> state=new ObjectMapper().readValue(raw,LinkedHashMap.class);
      var requested=AuthSourceState.group(state,"accounts").stream().map(row->AuthSourceState.text(row,"account_id")).toList();
      AuthSourceState.validate(state,requested);
      AuthSourceState.group(state,"sdk_message_grants").get(0).put(field,"10000000-0000-4000-8000-000000000099");
      assertThatThrownBy(()->AuthSourceState.validate(state,requested)).as(field).isInstanceOf(IllegalStateException.class);
    }
  }

  @SuppressWarnings("unchecked")
  @Test void validUntilTracksEarliestFutureBoundaryAndCollapsesToZeroOnceExpired()throws Exception {
    var raw=Files.readAllBytes(Path.of("../pkg/authoritysource/testdata/auth-state-v1.json"));
    Map<String,Object> state=new ObjectMapper().readValue(raw,LinkedHashMap.class);
    // Mirror the Go golden contract (auth_state_test.go) deterministically instead of
    // sampling a live clock. The shared frame is historical: not_before is the 2026-01-01
    // cut (1767225600000) and every expiry is the 2027-01-01 cut (1798761600000). Inside
    // the window the earliest future boundary is the 2027 cut; once it is in the past no
    // raw lease renews a saved authority cut, so the window fails closed to zero.
    assertThat(AuthSourceState.validUntil(state,1767225600001L)).isEqualTo(1798761600000L);
    assertThat(AuthSourceState.validUntil(state,1798761600000L)).isZero();
  }
}
